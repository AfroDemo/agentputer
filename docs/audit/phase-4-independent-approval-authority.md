# Phase 4: Independent Human Approval Authority

**Status:** Assessment only; implementation remains blocked  
**Assessment date:** 2026-12-21

## Recommendation

Use the desktop helper as the independent approval authority for both project writes and command execution. Keep FastAPI's browser review as the normal first review, but do not treat its approval state, a client flag, or an app-held signature as authorization.

The helper runs as the interactive user, owns the native confirmation UI and approval-signing key, and is the only process allowed to apply project writes or issue command tickets. It does not run shell commands, access Docker, or receive root privileges. The project-access API is restricted to selected grants; the approval API accepts only validated immutable proposals. The execution broker receives no private key and independently applies its own command and container policies.

One helper process can serve these roles against a compromised FastAPI process, but it remains a single trust root: compromise of the helper defeats its own approval boundary and exposes the user's ordinary filesystem authority. Do not claim protection against helper compromise. Keep project I/O, confirmation, and signing code minimal and separated by narrow internal interfaces; if the threat model later includes helper compromise, process separation and a different user/session design will be required.

The rootful Docker socket must remain inaccessible to `puter-lab-app`, the desktop helper, approval code, and `puter-lab-exec`. The rootless Docker socket remains private to `puter-lab-exec`.

**Important prerequisite:** the interactive user is in the `docker` group. A helper launched normally from that user's session is likely to inherit the supplementary Docker group and therefore gain root-equivalent access to `/var/run/docker.sock`. Do not launch it that way. Preserve the user's existing group membership, but run the helper through a reviewed service boundary that explicitly omits the Docker GID and verify the helper process's actual supplementary groups and socket access without connecting to the rootful daemon. If the helper cannot both show native UI and run without the Docker GID, stop and redesign the desktop bridge; do not waive this boundary.

## 1. Trust architecture

```text
Browser
  └─ FastAPI (`puter-lab-app`)
       ├─ conversation and proposal DB
       ├─ browser review (useful UX; not independent authorization)
       ├─ project-helper IPC ──> Desktop helper (interactive UID)
       │                         ├─ project grants and bounded file operations
       │                         ├─ native confirmation UI
       │                         ├─ private approval-signing key
       │                         └─ no shell, no Docker socket/group
       └─ broker IPC + one-time ticket + snapshot
                  └─ `puter-lab-exec` verifies ticket and policy
                       └─ private rootless Docker socket
```

Trust boundaries:

- **FastAPI is not an approval authority.** It may submit or replay a proposal request, but it cannot approve it. A helper dialog must show the exact validated action and wait for an explicit human confirmation.
- **The desktop helper is the human-approval authority and project-write executor.** It validates project grants and content, displays the actual diff/command, journals the user's decision, and only then applies a file batch or signs a command ticket. It never accepts a caller's `approved=true` assertion.
- **The execution broker is the command-policy authority.** It verifies the helper signature and ticket binding, then independently enforces its configured executable, image, snapshot, network, resource, timeout, and output restrictions. A valid signature cannot broaden those restrictions.
- **The browser is untrusted for authorization.** Its review UI remains valuable, but no browser JavaScript holds a signing key or talks directly to helper/broker sockets.
- **The helper itself remains highly trusted.** It runs with the interactive user's normal filesystem authority. A compromised helper can bypass its own UI, alter user-owned files, and issue tickets. The design protects against compromised FastAPI, not compromised helper, desktop session, kernel, or administrator.
- **The helper's process credentials must be narrower than the interactive login's credentials.** It must not inherit the user's supplementary `docker` group, open/inherit the rootful socket, or receive rootless Docker access. Verify its actual process group list and effective socket permissions; do not test by connecting to the rootful daemon.

The helper API is not a generic filesystem service: no absolute-path operations, arbitrary project roots, shell/process execution, Docker commands, image pulls, mounts, or arbitrary command strings. Project grants remain explicit and revocable. The broker never receives the helper's private key or a project/helper socket.

## 2. File-write approval sequence

1. The model proposes file operations. FastAPI validates the request shape and persists a proposal as it does today; the project helper independently validates the selected grant, operation types, relative paths, exclusions, content size/encoding, original hashes, and proposed content.
2. The browser displays the proposal and the user may approve or reject it. This is the ordinary review step and preserves Phase 3 behavior, but the resulting app DB status is not authorization.
3. If browser-approved, FastAPI submits the immutable proposal ID, project/grant ID, operation IDs, and canonical payload hash to the helper. It cannot supply an “approved” flag as proof.
4. The helper reloads or reconstructs the exact operation from the approved payload, rechecks the grant and current file hashes, then builds the native confirmation from validated operation data—not from the model's description or browser summary.
5. The native UI presents the exact project, relative paths, operation types, diffs/deletions, and affected-file count. The user confirms or rejects. Closing, timing out, or losing the desktop session rejects the action.
6. Only after confirmation does the helper record an approval event, durably journal the operation intent and undo data, and apply the exact operation batch. It rechecks hashes immediately before mutation and uses the existing atomic-write/no-follow principles. Multi-operation apply preserves all-or-rollback behavior.
7. The helper returns a signed or authenticated receipt bound to proposal, grant, operation/batch hash, decision, and actual outcome. FastAPI persists the receipt/result and updates conversation tool results. The receipt is evidence, not permission to execute a different operation.
8. Undo requires a new browser action and a new native confirmation. The helper checks the applied hash and restores only when the file still matches the expected state.

Proposal status in the FastAPI database is informational to the helper. The helper's journal is authoritative for whether native confirmation occurred and whether application succeeded. If helper and app state disagree, show an explicit unresolved status; never infer approval or retry the mutation.

## 3. Command-execution approval sequence

1. The model proposes a structured command. FastAPI persists an immutable proposal, but does not execute it or sign an execution capability.
2. The app obtains a bounded snapshot through the selected project grant. The helper creates/validates the sanitized manifest and records its digest, grant ID, and snapshot ID. FastAPI can transport the snapshot but cannot change it without changing its digest.
3. FastAPI submits the exact executable identifier, argv, working directory, conversation/project/proposal IDs, snapshot ID/digest, and the proposed policy profile to the helper.
4. The helper validates the command against its locally installed policy, confirms the snapshot/grant binding, and constructs the native confirmation from the structured payload and fixed policy—not from a model-supplied “expected effects” paragraph.
5. The helper displays the exact command and constraints. Denial, dialog dismissal, expiry, missing desktop session, invalid snapshot, or policy mismatch creates no ticket.
6. After explicit native confirmation, the helper appends an approval record and issues one short-lived signed ticket bound to this exact operation.
7. FastAPI forwards the ticket and exact snapshot to the broker over its restricted IPC. The broker verifies the signature and all bindings, then independently applies broker-owned policy. It atomically consumes the ticket before starting one execution.
8. A duplicate request for the same ticket/execution returns recorded status; it never starts a second command. Changed arguments, snapshot, image, working directory, environment, or resource policy invalidate the ticket.
9. Actual exit status, output, timeout/cancellation state, cleanup state, and changed-file manifest return from the broker. FastAPI persists the result. Command-produced file changes remain in the disposable snapshot and are returned as ordinary file proposals; applying them requires the full browser plus native file-write approval sequence.

The helper issues authorization; it does not submit Docker API requests or start/stop containers. Only `puter-lab-exec` controls its private rootless daemon.

## 4. Native confirmation requirements

Use a clearly branded OS-level window from the interactive user's session. It must distinguish “Puter AI Coding Lab” from the project/app name, state that the browser review is not the final authorization, and show **Confirm once** and **Reject**. No default-positive action, approve-all, remember-this-choice, or persistent permission.

### File changes

Show:

- project display name and selected grant identity; show the canonical path as context without using it as authorization;
- proposal and operation IDs in a compact details view;
- every relative path, operation type (create/edit/patch/delete), and affected-file count;
- full actual diff and relevant original content for deletion; clearly emphasize destructive operations;
- original/proposed hashes or a readable short fingerprint, and whether the file changed since proposal;
- exact result of confirmation: only the displayed immutable payload can be applied.

For multi-file changes, show the complete file list and each diff in one review surface. The user must be able to inspect all changes before confirming the atomic batch. Never replace unseen content with only a model summary. If a batch exceeds the helper's display/validation limits, reject it and require smaller proposals; do not silently truncate and approve.

### Command execution

Show:

- exact executable identity and ordered argument list (not an ambiguous shell string);
- working directory relative to `/workspace`;
- project name/ID and snapshot digest plus file-count/size summary;
- fixed image digest and policy version;
- actual environment profile/overrides (no secrets or arbitrary model-supplied variables);
- timeout, CPU, memory, PID, scratch, output limits, concurrency, and network state;
- mounts and filesystem access: disposable snapshot only, no original-project write, host home, app DB, credentials, Docker socket, or network;
- expected policy-level effects, generated by helper/broker policy. State that build/test tools may modify files in the disposable snapshot and returned changes need separate review.

Do not claim to predict arbitrary command effects. Long-running commands still receive one approval to start; the broker enforces the fixed timeout and the user can Stop through the app. No additional ticket authorizes changed commands or a second run.

## 5. Approval ticket and broker verification

Use a standard signed envelope (for example, deterministic CBOR with COSE Sign1 and Ed25519) rather than inventing custom signing/serialization. Canonical encoding is required so app, helper, and broker hash the same fields.

Ticket claims should include:

- schema version, issuer/helper identity, key ID, audience `puter-lab-exec`;
- random ticket ID (`jti`), issued/not-before/expiry times, and helper approval-event ID;
- immutable proposal ID, execution ID, conversation ID, opaque project/grant ID, and operation kind;
- canonical command-payload hash (executable ID, exact argv, cwd, environment profile, timeout, output limit);
- snapshot ID and cryptographic snapshot digest;
- fixed image digest and broker policy ID/version/digest;
- resource profile, network policy, and any allowed mount profile.

Never put private keys, credentials, or unnecessary absolute host paths in the ticket. Ticket contents are integrity-protected but not necessarily confidential; treat the ticket as a short-lived bearer capability and keep it out of browser JavaScript and model messages.

### Key ownership and trust bootstrap

- The helper creates/owns the private signing key, readable only by the helper identity. FastAPI and the execution broker never receive it.
- The broker uses a public key provisioned through an administrator-controlled, root-owned configuration path before operation. No trust-on-first-use or key enrollment through FastAPI IPC.
- Key rotation/revocation is an explicit administrative operation. Tickets carry a key ID and short expiry; the broker rejects untrusted, revoked, or unsupported key IDs.
- The helper's native confirmation and approval journal are the evidence that a person confirmed a ticket. A signature alone proves only that the helper key signed it.

### Broker checks (all mandatory)

1. Authenticate the IPC peer UID and enforce the broker audience/protocol.
2. Verify the signature against the pinned, non-revoked helper public key; validate issue time, expiry, key ID, and schema.
3. Recompute the canonical proposal hash and compare all ticket fields with the submitted structured command, IDs, snapshot, and policy.
4. Recompute the snapshot digest and independently validate the manifest, archive paths/types, count/size/depth limits, and symlink/hardlink policy.
5. Enforce the broker's own executable allowlist and per-executable argument grammar, fixed image digest, working-directory confinement, environment, no-network policy, mounts, capabilities, seccomp, no-new-privileges, and resource limits. A ticket may select only a broker-configured profile; it cannot override one.
6. In one durable transaction, claim the ticket ID and execution ID before enqueueing. Persist a uniqueness constraint on the ticket ID. If already consumed, return the recorded execution state; never execute again.
7. If policy, journal, storage, signature, or snapshot verification is unavailable, fail closed. If the broker restarts with a consumed ticket and uncertain process state, mark it interrupted and clean up; never automatically replay.

The helper should verify its own proposal hash, grant, current state, command policy, and snapshot source before asking the user. The broker remains the final authority for command execution policy.

## 6. Independent records and recovery

### Helper journal

Maintain a helper-owned, permission-restricted append-only journal separate from the FastAPI DB. Record:

- request/decision IDs, proposal hash, project/grant ID, operation kind, and helper policy version;
- which validated details were displayed (hash/fingerprint, paths, command summary, resource profile, UI version);
- user decision and timestamp, cancellation/expiry, ticket ID/hash and expiry;
- file-operation intent/result, original/applied hashes, undo material reference, and recovery state;
- broker submission correlation and receipt, when returned.

Avoid logging file content or secret environment values unnecessarily. Journal hashes can make accidental edits detectable, but do not make the log tamper-proof against helper compromise or the interactive user.

### Broker journal

Keep ticket IDs/hashes, proposal and snapshot hashes, execution ID, accepted/started/finished state, exit code, timeout/cancel/termination reason, bounded output references, cleanup result, and timestamps under `puter-lab-exec`. It must not open the FastAPI database or write into helper state.

### Failure rules

- **Dialog rejected, dismissed, unavailable, or expired:** record denial/timeout; no file write and no ticket.
- **FastAPI restarts while a dialog is open:** helper closes the pending request as interrupted; it does not issue authorization later. User must submit a new review.
- **Helper restarts:** pending dialogs are lost and rejected. Completed file operations reconcile from the helper journal and file hashes. An issued command ticket is never auto-submitted by app recovery; its short expiry and broker one-use journal limit its use. Any accepted/uncertain execution is interrupted, cleaned up, and not replayed.
- **Broker restarts:** consumed tickets remain consumed in its durable journal. Running/uncertain work is terminated/reconciled and marked interrupted; the same ticket cannot start another container.
- **Cancellation/timeout:** command cancellation is a broker operation; helper approval does not grant indefinite execution. Broker returns actual final state and verifies child/container cleanup.
- **Duplicate prompts:** deduplicate by proposal ID plus payload hash, serialize native confirmations, rate-limit requests, and provide a clear reject/close action. Repeated build/test operations each require a new helper confirmation.
- **Audit persistence failure:** do not report success-shaped fallback. A helper cannot mutate a file without first persisting its intent; if result persistence fails, report unresolved and reconcile by operation ID. A broker cannot start without durable ticket consumption.

## 7. Existing Phase 3 impact and policy differences

The current FastAPI implementation records browser approval and performs `ProjectFilesystem.apply_changes()` itself. It also handles stale hashes, batch rollback, undo, and audit recovery. In the target design:

- retain browser review, per-operation approve/reject, proposal history, and undo UI;
- change the browser approval route to submit an approval request to the helper, not apply files;
- have the helper own authoritative current-hash validation, native confirmation, atomic batch apply/rollback, undo journal, and native decision history;
- have FastAPI persist a signed/authenticated helper receipt and reconcile by operation ID after restart;
- keep model tool results correlated by `tool_call_id`, returning the helper's actual result;
- revalidate stale proposal/error refresh behavior before reusing the current UI workflow.

File writes and commands require the same independent human confirmation but show different evidence and execute through different boundaries:

- **File write:** helper applies an exact validated diff directly to the selected project; it can provide reliable stale checks and undo.
- **Command:** helper only issues a narrowly bound ticket; broker independently sandboxes execution. The original project is never mounted or written by the command. Changed files return as a new file proposal and need a new browser review plus helper confirmation.

Browser approval remains mandatory initially to preserve the established review experience and catch unwanted proposals early. It is not the security gate; native helper confirmation is. To reduce friction without weakening authorization, keep summaries in the browser, show complete details in native review, group bounded file batches, and support “open full diff” before confirming. Do not cache approvals or allow repeat-command grants.

## 8. Threat model and residual risks

### Addressed against a compromised FastAPI process

- It cannot read the helper's private key or fabricate a valid signature.
- It cannot write project files without a native helper confirmation.
- It cannot cause a different operation to execute after confirmation because the ticket binds the canonical operation/snapshot/policy hashes.
- It cannot make the broker accept unsupported commands, images, mounts, network, or resource overrides; broker policy is independent.
- It cannot reuse a consumed ticket or cause automatic replay through app recovery.
- It cannot reach the rootful Docker socket or the private rootless Docker socket, **provided** the helper's runtime group set is verified to exclude `docker`.

### Not addressed

- **Compromised desktop helper or signing key:** attacker can forge approvals and has the helper's user-level filesystem authority. The broker still enforces sandbox policy, but cannot distinguish a forged helper ticket from a human-approved one.
- **Compromised interactive desktop/session:** attacker can click the native dialog or control the user's processes.
- **Kernel/root compromise:** can bypass Unix permissions, inspect processes, or alter services and journals.
- **Malicious content within an explicitly granted project:** native display helps users inspect it, but cannot guarantee a person understands every diff or command. Secret exclusions are not complete secret discovery.
- **Prompt fatigue/social engineering:** a compromised app may repeatedly trigger native prompts. Rate limiting, visible app identity, serialized dialogs, and deny-by-default reduce but do not eliminate this risk.
- **Host authority retained by the interactive user:** that user remains in the `docker` group per the prior decision. This grants the user's ordinary login processes root-equivalent access to the rootful daemon. The helper is an exception that must be launched with a verified supplementary group set excluding `docker`; until that is proven, the helper is not safe to run as designed. This design cannot protect the host from a compromised interactive account or a helper process that retained the Docker GID.

Do not represent helper signatures as proof against helper compromise or claim complete protection from a malicious desktop user/session.

## 9. Implementation stages and remaining blockers

1. **Approve this trust model:** helper confirmation is mandatory for every file batch and command; browser approval remains a preliminary review. Define helper/broker key bootstrap and key rotation.
2. **Specify protocol and UI contracts:** canonical ticket encoding, request schemas, payload/hash rules, native prompts, denial/expiry behavior, helper journal, broker journal, and policy versioning.
3. **Implement file confirmation only:** helper validates proposals, displays actual diffs, journals, applies/rolls back, and supports undo. Keep FastAPI from directly writing projects. Re-run Phase 3 acceptance workflows.
4. **Implement command ticket verification:** publish the helper public key through approved configuration; test signature, payload tamper, expiry, wrong audience, policy mismatch, duplicate, and replay rejection with harmless fixed probes. No model-facing terminal tool.
5. **Verify rootless execution and resource/storage controls:** complete every capability gate in the execution-isolation assessment. The broker must prove isolation independently.
6. **Enable commands last:** only after project-helper approval, ticket verification, rootless runtime, storage cap, restart/cancellation, audit, and live acceptance tests pass.

Still blocking implementation: approved service identities and socket permissions; a native-UI helper launch method that demonstrably strips the interactive user's Docker supplementary group; project-access helper and grant lifecycle; app-owned SQLite migration; helper native confirmation UX; approval-key bootstrap/rotation; rootless Docker capability tests; quota-backed storage for all execution data; and verified CPU, memory, PID, timeout, output, network, filesystem, and cleanup limits.

## Approval decisions still required

1. Accept the desktop helper as a trusted user-level component whose compromise is outside the protection claim.
2. Approve helper-owned native confirmation for every file batch and every command, with the browser approval retained as a mandatory first review.
3. Approve key provisioning/rotation by an administrator-controlled path, not trust-on-first-use or FastAPI.
4. Approve the native display limits and the rule that an oversized/uninspectable file batch must be split or rejected.
5. Approve the helper launch approach only after proving it can display native UI while excluding the interactive user's Docker GID; do not change the user's group membership.
6. Approve the outstanding service-account, project-grant/socket, SQLite migration, rootless runtime, storage quota, and resource-control prerequisites from the previous assessments.

No application, database, service, account, Docker, or system configuration changes were made. This is a source-grounded architecture assessment; tests were not run.

## Source references

- Prior project-access assessment: [`phase-4-project-access-and-service-migration.md`](./phase-4-project-access-and-service-migration.md)
- Prior execution-isolation assessment: [`phase-4-execution-isolation-design.md`](./phase-4-execution-isolation-design.md)
- `app/main.py:682-919` — proposal creation, browser approval/rejection, write application, and undo.
- `app/filesystem.py:665-1012` — proposal validation, stale checks, atomic apply/rollback, and undo.
- `app/database.py:761-1024` — proposal persistence, state transitions, and audit events.
- `app/static/app.js:682-720, 758-840` — proposal review actions, loading, and UI result handling.
- `tests/test_change_proposals.py` and `tests/test_file_changes.py` — current proposal/approval/undo regression coverage.
