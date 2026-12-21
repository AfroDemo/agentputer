# Phase 4: Execution Account and Rootless Docker Isolation Design

**Status:** Assessment only; implementation blocked  
**Assessment date:** 2026-12-21

## Decision

Use two separate, unprivileged service identities:

1. `puter-lab-app` runs the FastAPI application and owns its SQLite data.
2. `puter-lab-exec` runs a narrow execution broker and owns a rootless Docker daemon.

Neither service account is a member of `docker`, has `sudo`, or can access the other account's private data. Keep the existing interactive account and its rootful Docker workflow unchanged. Do not give the app a Docker Engine socket. It submits only a one-time, user-approved execution capability to a small broker IPC interface.

The app must also stop running as the current interactive account before terminal execution is enabled: that account belongs to `docker` and can access `/var/run/docker.sock`. A separate broker does not remove that existing authority from a FastAPI process running under the same account.

This design is not ready to implement until an administrator has approved the required service identities, project-access mechanism, and quota-backed storage, and the rootless runtime passes the capability gate at the end of this document.

## 1. Current application architecture and trust boundaries

The inspected application currently has no terminal tool, Docker client, execution broker, or model-facing command endpoint.

```text
Browser: Puter.js model loop and UI
  ├─ read-only project tools ──> FastAPI /api/tools/execute
  └─ file-change proposals ────> FastAPI /api/change-proposals
                                  ├─ ProjectFilesystem
                                  └─ SQLite database
```

- [`app/__main__.py`](../../app/__main__.py) starts Uvicorn on `127.0.0.1:8000`.
- [`app/static/agent.mjs`](../../app/static/agent.mjs) performs the Puter tool loop in the browser. Read-only calls go to `/api/tools/execute`; file changes are submitted as proposals and wait for the UI's result.
- [`app/main.py`](../../app/main.py) validates selected-project context, serves the API, persists proposal state, and applies approved file changes. Its only `subprocess.run` call launches `zenity` with fixed folder-selection arguments; it is not model-controlled execution.
- [`app/filesystem.py`](../../app/filesystem.py) constrains file operations to relative paths, rejects symlinks during traversal, and excludes `.env`, common key/credential files, `.git`, and other paths. These are application-level controls; they do not reduce the OS privileges of the FastAPI process.
- [`app/config.py`](../../app/config.py) stores SQLite under `~/.puter-ai-coding-lab/experiments.sqlite3` by default, or under `PUTER_LAB_DATA_DIR`.
- [`app/database.py`](../../app/database.py) persists conversations, messages, file-change proposals, operations, and change events. It has recovery behavior for unanswered tool calls, but no execution-specific records or broker journal.
- [`app/static/app.js`](../../app/static/app.js) displays file diffs and requires a browser action for approval. Deletion and undo receive explicit confirmation. Approved file operations remain auditable and undoable.

The browser-side system prompt prohibits shell, terminal, Git, package installation, and arbitrary filesystem access. The server has a loopback binding, trusted-host checks, and same-origin checks for browser write actions. These do not authenticate a local OS process to a future broker and do not change the process's Linux identity.

**Current privilege issue:** the FastAPI process is normally launched by the interactive account. That account belongs to `docker`, so the process can access the rootful socket unless run under a different identity or otherwise proven to have dropped that group. A Docker context selection is not a privilege boundary.

**Current UI/approval caveat:** the worktree includes the uncommitted workspace redesign in `app/static/app.js`, `app/static/index.html`, and `app/static/styles.css`, plus [`docs/implementation/phase-1-workspace-redesign.md`](../implementation/phase-1-workspace-redesign.md). The inline proposal UI retains explicit approve/reject actions, delete/undo confirmations, and the `tool_call_id` result-map contract. However, the current `runChangeAction` error handler only displays the HTTP error; it no longer reloads the persisted proposal after a failed action. The backend can mark a stale operation failed and return HTTP 409, leaving the displayed proposal and waiting model turn stale while the page remains open. On refresh, conversation recovery marks unanswered tool calls interrupted rather than replaying them. The implementation note says approval behavior was preserved, but this error-recovery difference is present in the current code. This audit does not change it; restore and retest this recovery path before relying on the UI for terminal-command approval.

## 2. Recommended account and service architecture

```text
Interactive user (existing workflow unchanged)
  └─ Browser: Puter.js, conversation UI, explicit review/approval
       │ same-origin API
       ▼
puter-lab-app (FastAPI, not in docker group)
  ├─ owns app DB and application data
  ├─ accesses only the selected project through a reviewed grant
  └─ private, narrow broker IPC; no Docker socket
       │ one-time signed capability + sanitized snapshot stream
       ▼
puter-lab-exec (broker + rootless dockerd, not in docker group)
  ├─ private rootless Docker socket under its own runtime directory
  ├─ fixed local image digest; no image pulls
  └─ disposable, quota-bound workspace and container
       │ only the sanitized snapshot is mounted
       ▼
    isolated command container
```

### Why two service accounts

The broker must control the rootless daemon, so it necessarily has access to that daemon's API. Run both as `puter-lab-exec`; do not share that socket with the application. Rootless Docker limits the daemon's host authority to that account, but it does not automatically confine containers to a project: any allowed bind mount can expose host paths readable by the daemon account.

The app account must not be in `docker` either. Otherwise a compromised or misrouted application process still has direct access to the rootful daemon. Keep the interactive account's membership and Docker context unchanged; the dedicated accounts have their own UID, home, groups, systemd user manager, Docker context, and rootless data directory.

The current app uses the server process to select and access arbitrary local project paths, and its folder picker invokes `zenity`. Moving it to `puter-lab-app` therefore requires a project-access design. Prefer a narrowly scoped grant for only the selected project (revoked on project change) or a trusted snapshot-export handoff; do not grant the service account the user's whole home. The UI/folder-picker behavior and migration of the existing SQLite database to an app-owned location must be designed and tested before deployment. `PUTER_LAB_DATA_DIR` provides a configuration point; the execution account must never receive access to that directory.

### Alternatives considered

| Approach | Decision | Reason |
|---|---|---|
| FastAPI directly uses the current user's rootless Docker socket | Reject | App and daemon share the interactive identity; the app already has access to the rootful Docker group/socket. |
| Separate rootless daemon, but FastAPI remains under the current account | Insufficient | The broker is separated, but the model-facing backend still runs with root-equivalent rootful-Docker access. |
| Rootful Docker socket passed to a container or broker | Reject | Violates the rootful-daemon boundary and grants host-root-equivalent control. |
| Ordinary host subprocess execution under a service account | Reject | Account separation alone is not a sandbox: commands inherit that account's files, environment, network, and host-level effects. |
| Dedicated app account plus dedicated rootless execution account and broker | Recommend | Separates app data, execution privileges, and Docker API access while preserving the interactive user's existing Docker workflow. |

## 3. IPC, authorization, and command representation

The broker must not expose a Docker API proxy. Its minimum application-facing interface is:

- `submit`: accept a valid one-time capability and bounded snapshot stream; return an execution ID.
- `status`: return the recorded state and result for an execution ID.
- `cancel`: request cancellation of a running execution; callable only through the trusted app path.

Use a Unix-domain socket in an administrator/systemd-managed runtime directory. Set directory and socket permissions so only the app service identity can connect; use `SO_PEERCRED` to verify the peer UID. Do not use the `docker` group for IPC. The rootless Docker socket remains private to `puter-lab-exec` and is never forwarded or mounted.

After the user explicitly approves a persisted proposal, the app backend issues a short-lived, single-use signed capability bound to:

- proposal and execution IDs;
- canonical command-payload hash;
- conversation and selected-project IDs;
- snapshot digest;
- fixed image digest;
- resource policy and expiry.

The broker verifies the signature and all policy fields, records the consumed nonce before starting work, and rejects replay. A model tool call or a client-supplied `approved: true` field is not authorization. The model never receives the signing key or a capability before user approval.

Represent commands as a structured executable identifier plus an argument vector, working directory relative to `/workspace`, and a fixed environment policy. Do not accept shell strings, shell operators, pipes, redirection, command chaining, arbitrary executable paths, arbitrary environment variables, arbitrary images, Docker flags, mounts, ports, or network settings from the model. The broker fixes the image digest, network mode, mounts, capabilities, seccomp profile, and resource limits. A finite policy can include reviewed operations such as `go test ./...`, `python -m pytest`, `npm test`, and `flutter analyze`; each exact invocation still requires its own approval.

The app has no user authentication beyond its local browser workflow. Same-origin checks help protect browser actions but are not broker authentication. The broker therefore relies on both peer credentials and the signed approval capability; local compromise of the app account remains a residual risk and must not provide a path to the rootful socket.

## 4. Snapshot and filesystem isolation

Never mount the selected repository directly from the user's home. The app should build a bounded manifest from the selected project using its existing path and exclusion logic, then stream the manifest and file bytes to the broker. The broker independently validates and copies the stream into its own quota-backed, per-job directory.

Snapshot handling must:

- accept regular files and directories only; reject symlinks, hard links, devices, FIFOs, absolute paths, traversal, duplicate paths, and unsupported metadata;
- revalidate every path and enforce per-file, file-count, total-byte, and depth limits;
- preserve no owner, group, ACL, xattr, or executable mode from the source unless a reviewed policy explicitly requires it;
- exclude the existing sensitive patterns and `.git`, while treating pattern exclusions as incomplete secret detection;
- never copy application DBs, credentials, the Docker socket, user-home configuration, or environment files;
- write only into broker-owned staging storage, with no shared writable directory under the user's home.

Run the container with only the broker-owned snapshot mounted at `/workspace`. The container sees no host home, application data, Docker socket, host credentials, devices, or other project paths. Use a disposable snapshot as the writable workspace. On completion, the broker returns a bounded changed-file manifest/diff; the app creates a normal file-change proposal and requires the existing user review before applying any output to the real project. A command never writes directly back to the selected repository.

## 5. Storage and resource enforcement

### Storage is a blocker

The inspected home filesystem is ext4 mounted at `/` without visible `prjquota`; no rootless Docker data directory exists. A Docker `--storage-opt size` value is not a substitute for a demonstrated hard quota on this rootless configuration.

Require an administrator-provisioned, dedicated capacity boundary for **all** execution-owned disk use: rootless Docker data/image layers, container writable layers, broker staging, per-job snapshots, and any persisted output spool. Preferred design: a dedicated filesystem or fixed-size volume with verified hard limits; ext4 project quotas on a dedicated mount are a candidate only after confirming filesystem feature support, mount configuration, quota inheritance, and actual enforcement. Do not enable quotas on the user's root filesystem as part of this assessment.

Use a service-wide hard quota for the rootless data root plus a per-job scratch quota. Keep concurrency at one initially so the service-wide cap has a clear bound. Image storage counts toward the quota. Only a pinned, locally supplied image digest is allowed and the broker must use pull-never behavior.

### Other limits

- Require cgroup v2 and the `systemd` cgroup driver; Docker can ignore container resource flags when cgroups are unavailable. The current account has `cpu`, `memory`, and `pids` delegated, but this must be rechecked for `puter-lab-exec`.
- Apply fixed CPU, memory, and PID limits. Verify effective cgroup values inside the running probe rather than trusting request flags or `docker inspect` alone.
- Enforce timeout in the broker using a monotonic deadline. On timeout or cancellation, stop then forcibly remove the container and verify its cgroup/process tree is empty.
- Use a read-only container root filesystem, `--network=none`, all capabilities dropped, `no-new-privileges`, and the default seccomp profile. Add only a bounded writable workspace and explicitly size-limited tmpfs paths.
- Bound total stdout/stderr and the changed-file output. Stream-drain both channels to avoid deadlock, persist a truncation flag and termination reason, and never allow command output to fill an unbounded host log.
- Treat command output and filenames as untrusted. Render output as text, neutralize terminal control sequences, and do not interpret it as HTML or terminal escape instructions. Redaction can reduce accidental disclosure but cannot reliably detect every secret printed from project contents.

Docker's rootless documentation notes that container AppArmor is unsupported in rootless mode. Do not count the `rootlesskit` AppArmor profile as container confinement. Seccomp and `no-new-privileges` must be separately verified.

## 6. Approval, persistence, audit, and recovery

Preserve the current proposal-first UX and audit model, but introduce distinct execution proposals and execution attempts:

- `execution_proposals`: immutable canonical command payload, payload hash, model tool-call ID, conversation/project IDs, snapshot digest, image digest, resource policy, status, and approval/rejection timestamps.
- `execution_attempts`: execution ID, start/finish times, exit code, timeout/cancel state, termination reason, bounded stdout/stderr, truncation indicators, and output-change manifest.
- append-only execution events: proposed, approved, rejected, queued, started, completed, failed, timed out, cancelled, interrupted, and cleanup outcomes.

Keep the application DB owned by `puter-lab-app`. The broker must not open it. The broker keeps only a minimal private journal for idempotency, consumed capabilities, live job IDs, and cleanup state; results return over IPC for the app to persist. Do not persist capability private keys or raw environment values in logs.

The UI must show the exact executable and arguments, working directory, fixed environment changes, image digest, timeout, CPU/memory/PID/scratch limits, network state, mount list, expected effects, and risk. Approve or reject one command at a time; no persistent command permissions and no approve-all. Any change to the command or policy requires a new proposal and approval.

On refresh, the app reloads the persisted proposal/execution status. Browser abort alone is not cancellation; the explicit Stop action must send a broker cancellation request. On broker or host restart, reconcile executions by ID/label, terminate any surviving container, mark uncertain work `interrupted`, and never replay it automatically. If the broker cannot prove the result, return an explicit interrupted/unknown tool result and require a new proposal. Existing conversation recovery already turns unanswered tool calls into an interrupted result; that behavior is appropriate, but must be tied to the durable execution record.

The only content returned to the model is the broker's actual result (exit code, status, timeout/cancellation reason, bounded output, truncation, and changed-file summary). Rejected, interrupted, or failed commands must not be described as successful.

## 7. Operational model

- Run rootless `dockerd` as a **user service** for `puter-lab-exec`; Docker documents rootless Docker as unsupported when configured as a system-wide `docker.service` with `User=`.
- Run the broker under the same execution identity or a narrowly scoped service process that can access only that account's rootless socket. Keep the broker IPC socket separate.
- If the execution account must keep its user service alive after logout or start at boot, enabling linger is a separate administrator decision. Do not enable it by default.
- Do not change the interactive user's group membership, Docker context, or rootful system service. The new execution account is not in `docker`, so its rootless installation can use its own context without modifying the user's workflow.
- Do not use `dockerd-rootless-setuptool.sh install --force` as a shortcut. The installed setup tool's `--force` bypasses both the rootful-socket check and a failed RootlessKit smoke test.
- On shutdown, stop accepting submissions, cancel/kill active containers, verify cleanup, persist final status, then stop the execution user's services. Keep the broker's operational logs separate from application logs.

## 8. Administrator-authorized prerequisites

No system changes were performed. Before implementation, an administrator must review and authorize:

1. Install the missing Ubuntu packages `uidmap` and `slirp4netns`; retain the existing official Docker CE and `docker-ce-rootless-extras` packages.
2. Provision distinct `puter-lab-app` and `puter-lab-exec` service identities. Neither may be in `docker` or `sudo`; do not alter the interactive user's membership.
3. Allocate each rootless account a unique, non-overlapping subordinate UID and GID range of at least 65,536 IDs. The current user's `100000:65536` range must not be reused.
4. Configure user systemd operation for the execution account. Linger is needed only if the service must persist without an interactive login.
5. Provide an IPC socket directory/permissions that allow only the app service identity to reach the broker, without granting access to the private Docker socket.
6. Design and provision limited access to the selected project for the app service identity; preserve current project boundaries and plan the existing folder-picker and SQLite-data migration.
7. Provision a dedicated quota-backed execution filesystem/volume. Confirm storage-driver compatibility, project-quota support/inheritance, hard-limit behavior, and cleanup before use.
8. Verify cgroup v2 and `cpu`, `memory`, and `pids` delegation for the new execution account. Any required systemd delegation change needs separate approval.
9. Make a pinned probe image available locally through an explicitly approved process. No image is currently available in the rootless store; the agent must not download one.

The active rootful daemon remains a separate concern. No stop, disable, socket removal, context switch, or group change is authorized by this assessment.

## 9. Staged implementation plan

1. **Identity and storage preparation:** perform only the separately approved account, subordinate-ID, service, IPC, and quota setup. Confirm app and execution identities cannot access the rootful socket.
2. **Broker-only capability proof:** implement no model tool. Verify peer credentials, signed one-use authorization, fixed image, network isolation, mount confinement, seccomp, capabilities, no-new-privileges, cgroup limits, storage hard cap, timeout, output cap, cancellation, and cleanup using harmless fixed probes.
3. **Snapshot and lifecycle core:** implement safe snapshot streaming, broker-owned staging, execution journaling, duplicate prevention, restart reconciliation, and no-replay behavior.
4. **Persisted command proposals and review UI:** add immutable proposal/audit records and explicit per-command approval. Return output changes as file proposals, not direct writes.
5. **Model-facing tool:** expose a command-proposal tool only after every capability gate passes. Keep execution disabled by default and fail closed on broker errors.
6. **Live acceptance:** test approval/rejection, cancellation, output accuracy, multi-call handling, duplicate submission, restart recovery, resource exhaustion, filesystem denial, storage hard limit, and user-reviewed output application.

## 10. Capability gate (all required before enabling command tools)

- [ ] `puter-lab-exec` has unique subordinate UID/GID mappings, no `docker`/`sudo` membership, and cannot access `/var/run/docker.sock`.
- [ ] `puter-lab-app` is not in `docker`; its process cannot access the rootful socket. The interactive user's Docker workflow remains unchanged.
- [ ] The rootless context and socket are owned by `puter-lab-exec`; the app can reach only the broker IPC, not Docker's API.
- [ ] Broker rejects wrong peer UID, invalid/expired/replayed capabilities, altered payload hashes, unsupported commands, and concurrent duplicate approvals.
- [ ] Only a locally present pinned image digest is used; pull attempts fail.
- [ ] Network isolation is demonstrated from inside the container; no DNS, route, or outbound connection is available.
- [ ] The container can see only its disposable snapshot and required runtime mounts; probes for home, app DB, credentials, Docker sockets, and unrelated host paths fail.
- [ ] Capabilities are dropped, `NoNewPrivs` is set, seccomp is active, and the root filesystem is read-only.
- [ ] CPU, memory, PID, timeout, output, and scratch limits are observed in adversarial-but-harmless probes; flags alone are not accepted as evidence.
- [ ] A disk-filling probe reaches the configured hard quota without exhausting the host filesystem; image store, writable layer, snapshots, and broker spool are covered.
- [ ] Timeout, user cancellation, backend shutdown, broker restart, and duplicate requests leave no surviving process/container and never auto-replay.
- [ ] Output is bounded, escaped, marked when truncated, safely persisted, and returned to the model only with the actual status.
- [ ] Audit records survive application restart and accurately associate approval, execution, result, cleanup, and conversation.
- [ ] Browser acceptance confirms a rejected command never runs, an approved command is executed once, and resulting files require a separate user review.

Any unchecked item keeps the model-facing command tool disabled.

## References

### Repository evidence

- [`app/__main__.py`](../../app/__main__.py): loopback server startup.
- [`app/main.py`](../../app/main.py): API, selected-project validation, approval checks, and fixed Zenity subprocess.
- [`app/filesystem.py`](../../app/filesystem.py): path confinement, exclusions, read-only tools, and file-change application.
- [`app/config.py`](../../app/config.py): SQLite data-directory configuration.
- [`app/database.py`](../../app/database.py): conversation recovery and proposal/audit persistence.
- [`app/static/agent.mjs`](../../app/static/agent.mjs): browser-side Puter tool loop.
- [`app/static/app.js`](../../app/static/app.js): proposal review, explicit approval, and tool-result delivery.
- [`docs/implementation/phase-1-workspace-redesign.md`](../implementation/phase-1-workspace-redesign.md): current UI redesign scope and its reported validation.
- [`tests/test_change_proposals.py`](../../tests/test_change_proposals.py) and [`tests/test_conversations.py`](../../tests/test_conversations.py): proposal and interruption-recovery coverage.

### External documentation

- [Docker Rootless mode](https://docs.docker.com/engine/security/rootless/)
- [Docker Rootless troubleshooting and limitations](https://docs.docker.com/engine/security/rootless/troubleshoot/)
- [Docker Rootless resource limits](https://docs.docker.com/engine/security/rootless/tips/)
- [Docker OverlayFS storage driver](https://docs.docker.com/engine/storage/drivers/overlayfs-driver/)
