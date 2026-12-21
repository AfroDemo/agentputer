# Phase 4: application identity and desktop IPC design

**Assessment date:** 2026-12-21
**Verdict:** **NO-GO for implementation**
**Scope:** Read-only architecture assessment. No application, database, account, service, or system configuration changes were made.

## 1. Executive verdict

Keep Phase 4 at **NO-GO**. A dedicated FastAPI identity and a root-owned, session-aware Unix-socket handoff are plausible design directions, but neither is implemented or demonstrated. In particular, the current application has the interactive user's filesystem and group authority, and there is no verified mechanism that maps a browser request to exactly one authenticated graphical session or delivers that session's Wayland endpoint without trusting application-supplied state.

The design must also be explicit about its confidentiality limit: a coding agent needs project content to reason about it. If the helper returns project contents to FastAPI, a fully compromised FastAPI process can read and potentially disclose everything within the helper's granted read scope. IPC can prevent FastAPI from forging native approval; it cannot make data already returned to FastAPI confidential from FastAPI.

The design direction worth retaining is:

1. Run FastAPI as a dedicated, unprivileged service identity, with private application state and no home, project, desktop-session, Docker, or sudo access.
2. Keep the helper and execution broker as distinct authorities.
3. Let a root-controlled session supervisor—not FastAPI—discover the eligible logind session, create a narrow socket endpoint, launch a fixed helper, and revoke the endpoint on session teardown.
4. Fail closed if there is not exactly one supported active session until trusted multi-session routing is designed.
5. Require the helper to independently validate and natively confirm every file batch and command; the broker independently validates one-use execution tickets.

These are design proposals, not verified security properties. The identity, session handoff, UI isolation, project-read policy, and receipt lifecycle remain gates. No proof-of-concept is authorized by this assessment.

## 2. Reconciled Git state and evidence labels

### Git state

- Branch: `main`.
- HEAD: `8200951124fba7cea00bd6e27fdda765b13d4fad`.
- The prior trusted-session assessment used `b1c4add`. The only commit after that reference is `8200951`, which adds the two prior audit reports; no application source changed between those references.
- `main` is reported as 10 commits ahead of the **local** `origin/main` tracking ref. No fetch was performed, so that ref is not asserted to represent the current remote.
- The worktree was clean before this report was added. Existing commits were not changed.

### Evidence labels

- **Verified local fact:** inspected repository source, process metadata, filesystem metadata, Git state, or local systemd documentation.
- **Documented capability:** described by the linked platform documentation; not thereby proven to work in this deployment.
- **Design proposal:** a candidate control to implement and test later.
- **Untested:** no implementation or runtime demonstration was made.

## 3. Current architecture findings

### FastAPI process and desktop assumptions

**Verified local facts:** FastAPI was running as PID `693460`, started by `python -m app` from an interactive shell, rather than a loaded `puter*` system or user service. It ran as UID/GID `1000:1000`, with supplementary groups including Docker GID `983`, sudo GID `27`, and ollama GID `984`. Its effective capability set was empty, but its capability bounding set was not empty and `NoNewPrivs` was off. The process inherited the interactive `HOME`, Wayland, and D-Bus environment.

No `puter-lab-app` passwd or group entry was found. There is no verified service identity, service unit, or systemd session integration for this application.

The source tree is not a suitable trusted service installation as currently permissioned: the repository's `app/` directory, `app/main.py`, and `app/static/` reported mode `0777`; `venv/bin/python` reported root ownership and mode `0755`. Do not launch a security-sensitive service from this mutable workspace. A future service needs an independently installed, root-controlled, non-writable code and dependency tree.

### Browser, Puter, and project access

The browser owns Puter authentication, model selection, streaming, and the model-facing agent loop. The UI calls `puter.auth.signIn()`; `agent.mjs` calls `puter.ai.chat()` and sends project-tool calls to FastAPI. No private Puter token is required by the backend.

FastAPI binds to loopback (`127.0.0.1:8000`) and restricts hostnames, but this is not per-user authentication. Puter sign-in is a browser-side state, not an authenticated FastAPI session. The same-origin middleware is a browser/CSRF defense, not OS-process or session authentication; non-browser local clients can construct HTTP requests and headers.

FastAPI currently:

- Invokes `zenity` for the folder chooser, with `Path.home()` as its initial location.
- Persists the selected project ID, path, and name in `app_settings`.
- Restores project paths from conversation history and can make a historical path the current selected project again.
- Directly lists, reads, and searches selected project files, and directly applies, undoes, and audits file changes.
- Records change actors as `local_user`; that value does not authenticate a particular person or graphical session.
- Executes an allowlisted set of filesystem tools, not arbitrary terminal commands.

Browser review is currently the authorization path: same-origin endpoints change proposal status and FastAPI applies approved operations. It is not independent approval. A compromised FastAPI process can bypass the browser flow, and compromised browser JavaScript can alter or omit its displayed review. The native helper and broker described below do not exist in this flow.

### Relevant source anchors

- Startup, app lifespan, host and origin checks, project lookup, and direct apply path: [`app/main.py`](../../app/main.py#L190).
- Home-dependent database default: [`app/config.py`](../../app/config.py#L5).
- Home-dependent Zenity picker and historical project restoration: [`app/main.py`](../../app/main.py#L490).
- Project reads and filesystem tool route: [`app/main.py`](../../app/main.py#L921).
- Browser-side Puter auth and agent loop: [`app/static/app.js`](../../app/static/app.js#L1639), [`app/static/agent.mjs`](../../app/static/agent.mjs#L197).
- Filesystem bounds and change implementation: [`app/filesystem.py`](../../app/filesystem.py#L935).

## 4. Dedicated application identity proposal

**Design proposal, not implemented:** provision a non-login `puter-lab-app` identity with a private primary group and no supplementary groups. It must not be UID 1000, a member of Docker/sudo/desktop groups, or share identity with the helper or execution broker. Give it no capabilities, no ambient capabilities, and `NoNewPrivileges`; use systemd restrictions as defense in depth.

The service should not depend on the interactive user's home, `XDG_RUNTIME_DIR`, Wayland variables, D-Bus, `zenity`, or project directory permissions. Make the data directory explicit at startup; do not allow `Path.home()` to silently choose a different database. Serve static assets from an immutable, root-owned installation. Send logs to the service journal with request metadata only, not prompt or file contents.

`ProtectHome=yes`, a distinct UID, and `ReadWritePaths=` alone do not prove that the service cannot read every project: they do not make all other host paths unreadable. A future service needs a reviewed filesystem namespace/root image or equivalent mandatory-access policy that exposes only application code, private state, required runtime libraries, loopback HTTP, and the one approved IPC endpoint. Verify this boundary at runtime; do not infer it from unit-file settings.

Suggested state:

- Private application state under a dedicated service-owned directory, e.g. `/var/lib/puter-ai-coding-lab`, explicitly configured and mode `0700`.
- SQLite database and backups private to the app identity, normally mode `0600`; no helper or broker reads the application database.
- Root-owned, read-only application code and dependencies outside the writable workspace.
- No shared writable path between the app, helper, broker, and project.
- No project path, Wayland socket, D-Bus socket, Docker socket, or inherited descriptor in the service namespace.

The actual active database is `/home/afrodemoz/.puter-ai-coding-lab/experiments.sqlite3` because `PUTER_LAB_DATA_DIR` was not set. Its measured metadata was: containing directory mode `0775`, file mode `0644`, size 217088 bytes; the home directory was mode `0750`. No `-wal` or `-shm` sidecar was present at inspection time. The database was not opened, queried, or copied, so its contents, journal mode, row counts, pending work, and integrity remain unknown.

## 5. SQLite migration and recovery proposal

The schema can hold request metadata, application settings, conversations and serialized messages/tool calls, absolute project paths, proposals and operations, original/proposed file contents, hashes, diffs, and audit events. The `request_history` table is not the whole experiment record: conversation messages are separately persisted. Browser provider/model selections are in browser storage, while project selection and conversation state are persisted in SQLite.

**Verified source facts:** `app/database.py` opens a connection per operation with a five-second timeout and enables foreign keys per connection. It creates tables additively with `CREATE TABLE IF NOT EXISTS`, sets `user_version=2`, and uses `BEGIN IMMEDIATE` in selected writes. No comprehensive, version-by-version migration framework or explicit journal-mode setting was found. Opening a conversation can update recovery state. Existing app code can resume approved operations after restart, so historical `approved` status is operational in the current implementation.

**Proposed migration sequence:**

1. Stop/quiesce all old and new writers; do not run old and new app versions concurrently against the same database.
2. Record source metadata and retain the original untouched as rollback material.
3. Use Python `sqlite3.Connection.backup()` (SQLite Online Backup API) to create a staged destination. Do not copy only the main file if WAL may be active; do not manually copy or delete `-wal`/`-shm`.
4. On the staged copy, verify `PRAGMA integrity_check`, `PRAGMA foreign_key_check`, `user_version`, expected tables/indexes, and row counts for each historical table. Record results without printing sensitive row contents.
5. Compare data/schema invariants, secure ownership and modes, fsync as appropriate, then publish the new database through an atomic same-filesystem cutover. Configure the service to fail closed if the explicit data path is missing or not private.
6. Preserve historical paths as history only. Clear or quarantine active selected-project settings. Opening an old conversation must not grant filesystem access or reactivate a project.
7. Keep proposed/approved/interrupted operations as historical records, but make all old approvals invalid for the helper and broker. Do not replay old approved operations; require a fresh proposal, fresh native confirmation, and a new session/grant generation.
8. Rollback only after stopping the new writer; restore from the retained snapshot using SQLite-aware procedures, not a simultaneous dual-writer arrangement.

Python documents `Connection.backup()` as a database-copy interface, and SQLite documents its Online Backup API as a consistent snapshot mechanism ([Python `sqlite3`](https://docs.python.org/3/library/sqlite3.html#sqlite3.Connection.backup), [SQLite Backup API](https://www.sqlite.org/backup.html)). This is a recommended procedure, not a migration tested against this database.

## 6. Application-to-helper IPC design

### Proposed boundary

```text
Browser / Puter (untrusted)
          |
          | loopback HTTP; no session authority
          v
FastAPI: UID puter-lab-app
  private DB; no project/home/Wayland/D-Bus access
          |
          | AF_UNIX; fixed endpoint; bounded versioned RPC
          v
Root-controlled session supervisor / socket activation
  logind-derived session state; fixed executable and environment
          |
          | inherited listener/connection, not app-selected argv/env
          v
Desktop helper: interactive UID, group/capability drop
  validates project grant and exact proposal; native confirmation
          |
          +---- file operations OR one-use execution ticket ----> separate broker
```

FastAPI must never start, stop, configure, or choose the helper executable; provide the helper's environment; send a trusted session ID; read its signing key; or set an approval flag. The helper must derive its session generation from the root-controlled launch/registration context, not a request field.

### Socket options

| Option | Benefits | Risks and conditions |
|---|---|---|
| Root-created, narrowly permissioned per-session pathname socket | Small interface; can live under `/run/puter-lab`, outside `/run/user/1000`; root-owned parent prevents the app from replacing the endpoint. Linux supports pathname permissions and `SO_PEERCRED`. | Socket path is routing, not authentication. App cannot choose the session. A session-aware root manager must create/remove the listener and deliver trusted session context to the helper. Multiple-session routing is unresolved. |
| Root-managed rendezvous/relay | Can expose one stable app endpoint, choose only an eligible session, reject ambiguity, and revoke routing on logout without exposing Wayland or the user bus. | Root process becomes a high-value parser/relay. Keep it small, fixed-function, no project access or signing key, bounded schemas, and no generic launch operation. It must not trust app-supplied session IDs or environment. |
| Separate IPC broker identity | Can mediate app/helper protocol and isolate parsing from the helper. | Adds another service identity, key/state lifecycle, socket, and trusted component. It still needs a root-controlled session registration; a broker that only trusts a session ID from FastAPI does not solve the problem. |

**Preferred direction for further design:** root-owned session supervisor plus socket activation or a minimal fixed-function rendezvous. Create endpoints in a root-owned runtime directory such as `/run/puter-lab`, with explicit restrictive directory/socket modes (for example, directory `0710` root:app and socket `0660` root:app); never rely on systemd defaults. Local systemd `systemd.socket(5)` documents `SocketUser=`, `SocketGroup=`, `SocketMode=`, and `DirectoryMode=`; its defaults include socket `0666` and directory `0755`, which are not suitable here without overrides. Linux `unix(7)` documents pathname permissions and `SO_PEERCRED` ([man page](https://man7.org/linux/man-pages/man7/unix.7.html)).

At connection time the helper should verify the kernel peer credentials equal the dedicated app UID (and expected GID as applicable). This distinguishes FastAPI from the helper because they have different UIDs; it does not distinguish FastAPI from another process running as the same app UID, nor identify the browser, human, or logind session. Do not use same-UID socket authentication.

RPC requirements: fixed protocol version and operation enum; strict schema with unknown-field rejection; bounded frame/message and file sizes; read/write deadlines; bounded outstanding requests; request ID plus payload hash; idempotent retry handling; rate limits; and explicit status/errors. A retry with an identical request ID/hash may retrieve the original status; the same ID with different content must be rejected. Fresh request IDs do not authorize actions: the helper must revalidate and show the exact operation in native UI.

The helper returns a verifiable receipt bound to the session generation, project grant, request ID, operation hash, expiry, and one-use ticket ID. FastAPI may store a copy but cannot mint or modify authority. The broker must independently validate the signature and scope, reject expired/stale generations, and record used ticket IDs to prevent replay. Trust bootstrap, key rotation, revocation, and helper-key protection remain unimplemented design work; no keys were created.

## 7. Trusted session handoff and graphical access

**Documented capability:** systemd-logind tracks sessions/seats and exposes `ListSessions`, session objects, and `SessionNew`/`SessionRemoved` signals through `org.freedesktop.login1` ([official interface documentation](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)). A root-owned supervisor can use these as a trusted source for session ID, UID, seat, and session lifecycle, then inspect the relevant session properties and fail closed.

**Not established:** logind does not, by itself, prove which Wayland socket belongs to the intended desktop, provide a safe display-environment handoff, or bind a browser request to that session. The current FastAPI process inherits `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, and D-Bus environment. Those values must not be copied from FastAPI or treated as authority. A per-UID user manager/environment is not an exact-session authentication boundary, particularly with multiple sessions or lingering.

### UI isolation comparison

1. **Direct Wayland:** The helper needs the correct compositor socket and display name. Direct access grants the helper a Wayland client connection; it does not grant FastAPI access if the socket and runtime directory are absent from FastAPI's namespace. A future systemd mount namespace could potentially expose only a trusted socket path and hide the rest of `/run/user/UID`, but this is untested. The exact endpoint still needs a trusted desktop/session source. The helper should not inherit the session D-Bus unless strictly needed.
2. **Desktop portal:** A portal can mediate specific UI operations over the session bus. The standard FileChooser portal is for file selection, not a generic arbitrary confirmation dialog. No generic standard approval-dialog interface was established. The helper would need a session D-Bus connection and a portal backend; neither is configured or tested here. Do not expose the user bus to FastAPI.
3. **Dedicated native UI bridge:** A fixed, root-launched helper can own the session-facing Wayland connection and expose only a narrow approval RPC. This best preserves the authority boundary, but is a new component with the same unresolved session discovery, endpoint handoff, UI lifecycle, and multi-session problems.

**Proposal:** Keep FastAPI out of `/run/user/UID` entirely. The root supervisor should derive session identity from logind and launch a fixed root-owned helper with a deliberately constructed environment and only the required Wayland endpoint (or already-open descriptor). If it cannot establish the exact session endpoint through a trusted integration, refuse to launch. Whether a socket-only bind mount works with the actual compositor/toolkit and remains usable without the rest of the runtime directory has not been tested.

## 8. Lifecycle, concurrency, and independent approval

### Ordered lifecycle proposal

1. **Boot/app start:** systemd launches FastAPI with the dedicated app UID, explicit private DB path, no interactive home/session environment, no project mounts, no Docker socket/FD, and no helper-launch authority.
2. **Session registration:** a root-controlled supervisor listens to logind, validates the exact active local graphical session and its UID/type/seat, and creates a fresh unpredictable generation. It obtains the Wayland endpoint only from a separately trusted desktop/session mechanism. No session is usable until every prerequisite is verified.
3. **Helper start:** the supervisor starts a fixed root-owned helper executable with a fixed argument/environment contract, drops supplementary groups/capabilities and enables `NoNewPrivileges`, then supplies the session-bound listener/endpoint. The helper refuses if peer identity, generation, UI endpoint, or session state is invalid.
4. **Endpoint publication:** supervisor exposes only the narrow AF_UNIX endpoint to `puter-lab-app`. The app does not choose a session ID. If more than one eligible graphical session exists and there is no trusted browser-to-session binding, return `ambiguous_session` and do not prompt.
5. **Project grant and agent context:** the user selects/grants a project through the trusted helper. The helper stores grant authority independently. FastAPI stores only a non-authoritative reference and history; a conversation's historical absolute path never reactivates a grant.
6. **Model and browser review:** Puter returns a structured operation. FastAPI validates the schema and records a proposal; the browser shows the proposal/diff as the normal workflow. This browser step is useful but cannot be treated as authorization under the stated compromise model.
7. **Native review:** FastAPI submits the structured request over the fixed socket. The helper verifies the app peer, active session generation, grant, path confinement, exclusions, current file state/hash, and payload hash; it renders the exact operation/diff/content in native UI and awaits explicit accept/reject. No browser approval flag is trusted.
8. **Result:** the helper performs the approved file batch or issues a bounded, one-use execution ticket. The broker independently validates a ticket and policy; it does not trust an app DB status or app claim. Command-produced file changes go through a separate fresh browser review and native helper confirmation.
9. **Logout/session replacement:** logind removal/inactivation or session replacement revokes the generation, closes/unlinks the endpoint, cancels pending confirmations, stops the helper and all descendants, and invalidates outstanding grants/tickets. A new session receives a new generation; no pending request is restored as approved.
10. **Restart:** FastAPI restart cannot start a helper or reactivate a grant. A helper restart gets a new incarnation/generation; pending prompts are canceled and old tickets rejected. A retry can query the prior request ID/status but cannot replay an approval.

### Concurrency and teardown requirements

The root supervisor must handle event races: check the session immediately before showing a prompt and again atomically with issuing a receipt/ticket; logout must win over a concurrent approval. Use a generation/epoch checked by helper and broker, cancel pending UI work on revocation, and persist one-use ticket consumption outside FastAPI. `SessionRemoved` is useful, but a missed signal, supervisor restart, or compositor restart requires a fresh authoritative reconciliation before serving requests.

FastAPI cannot distinguish which graphical session submitted a localhost HTTP request. `SO_PEERCRED` sees the single FastAPI service, not the browser. Until a trusted browser-to-session bridge is designed, allowing multiple concurrent graphical sessions is a **fail-closed condition**, not a routing heuristic.

## 9. Threat model and residual risks

Assume FastAPI and browser JavaScript are fully compromised:

- FastAPI can fabricate any proposal and request native prompts. The helper must show the exact normalized path, operation, diff/content, and risk independently; native confirmation is the authorization point. Add request rate limits and a clear trusted application identity in the prompt to resist prompt flooding/social engineering.
- FastAPI cannot be allowed to approve, sign, select a helper executable/session, set helper environment, read the helper key, or issue broker tickets. A UID-checked socket is necessary but does not prevent a compromised app from sending malicious valid-schema requests.
- If helper read/search RPCs return source contents to FastAPI, a compromised app can request and exfiltrate those contents. A functional agent needs a deliberate project-read grant; exclude secrets in helper code, cap reads, and document that content is exposed to the model/provider. If this residual is unacceptable, do not return project contents to FastAPI; move model/tool orchestration into a separately trusted component or abandon that threat-model requirement.
- The helper runs with the interactive user's filesystem authority. Its own project confinement must be enforced independently (e.g. rooted directory descriptors/open-beneath checks, symlink/race resistance, helper-side excludes). It is not OS-confined to one project merely because the UI selected it. Same-UID malware and the user can also interfere with a same-UID helper; this design only separates the dedicated FastAPI identity, not the desktop account from all of its processes.
- A compromised browser can lie about what was reviewed. Preserve the browser diff as UX, not authority. The helper must re-read/recompute the current operation before native confirmation.
- The app-owned SQLite database is mutable by a compromised app; it is history, not an approval ledger. Receipts and ticket-use state must be independently verifiable by the broker.
- The localhost API currently has no OS-user/session authentication. If the service is shared among local users, add a separate browser/API authentication design; loopback binding and `Origin` checks are insufficient.
- No rootful Docker connection was made or tested. The future service must not join Docker/sudo groups, receive Docker socket descriptors, or see either rootful or rootless Docker socket paths.

## 10. Acceptance criteria and current status

| Criterion | Status | Evidence / required proof |
|---|---|---|
| FastAPI runs as a dedicated UID, not the interactive user | **Fail today** | Current process UID is 1000; no `puter-lab-app` account exists. |
| FastAPI has no Docker/sudo/desktop supplementary groups or capabilities | **Fail today** | Current process has Docker/sudo/ollama groups; `CapBnd` is non-empty and `NoNewPrivs` is off. |
| App state is private and independent of the interactive home | **Fail today** | Default DB path uses `Path.home()`; actual DB is under the user's home with permissive file/directory modes. |
| App cannot read project files directly | **Fail today / unproven for proposal** | Current server directly reads project paths. A service namespace or MAC policy has not been implemented or tested. |
| App cannot access Wayland or D-Bus | **Fail today** | Current process inherits both session environments; no isolated service exists. |
| Session identity is from a trusted source | **Partially documented, unproven** | logind exposes session lifecycle and properties; no root supervisor or trusted Wayland endpoint mapping exists. |
| App cannot choose helper executable, environment, session, or approval | **Unproven** | No helper/IPC protocol exists. Future launch must be root-controlled, fixed, and reject app-supplied session/environment data. |
| IPC authenticates FastAPI but not by same UID | **Not implemented** | `SO_PEERCRED` can identify a distinct service UID; it does not authenticate a browser/human/session or distinguish same-UID processes. |
| Session-specific socket and logout invalidation | **Not implemented** | No session supervisor, socket, generation, or revocation mechanism exists. |
| Native approval is independent; broker checks tickets/replay | **Fail today** | Current FastAPI applies browser-approved changes directly; no helper, broker, signature, or one-use ticket exists. |
| SQLite migration is safe and recoverable | **Not established** | Database was not opened or migrated; no backup/integrity results exist. |
| No Docker socket or inherited Docker FD | **Not demonstrated** | No daemon was contacted; no isolation policy or runtime verification was performed. |

## 11. Unresolved blockers and concrete failure conditions

Do not proceed if any of the following occurs:

1. The root manager cannot establish a trusted active session and the exact Wayland endpoint without accepting values from FastAPI or an untrusted per-user environment.
2. More than one eligible graphical session exists and there is no trusted way to map the browser request to one; reject rather than guess.
3. FastAPI can traverse a project path, access `/run/user/UID`, connect to the user D-Bus/Wayland socket, inherit an FD, or influence the helper's executable/argv/environment.
4. The helper cannot render the exact requested operation and recomputed diff, or logout can race with ticket issuance without revoking it.
5. The broker accepts app DB status, a caller-supplied session ID, or a replayed/expired receipt as approval.
6. Old `approved` operations can be resumed after migration or a helper/session restart.
7. Project-read RPC returns content beyond the explicit grant/exclusion/size policy, or the project-content disclosure risk is unacceptable.
8. Service code remains writable by the interactive user or application identity.
9. SQLite backup verification, ownership/mode checks, or rollback checks fail.

## 12. Minimum privileged changes for any future PoC; recommendation

No privileged changes were made. A separately authorized future PoC would require, at minimum:

- A dedicated service user/group and a root-owned, read-only application installation; no reuse of the mutable workspace tree.
- A private service state directory and a controlled, quiesced SQLite backup/cutover procedure.
- A root-owned systemd service/socket or session supervisor; explicit socket ownership/modes and a root-owned runtime directory.
- A trusted logind/desktop-session integration that validates exact UID/session/seat/type and safely supplies the Wayland endpoint. This may require privileged systemd or desktop-session integration; the exact mechanism is unresolved.
- A helper launch contract with fixed executable/arguments/environment, dropped supplementary groups/capabilities, `NoNewPrivileges`, descriptor allowlist, and session-bound stop/descendant teardown.
- A tested filesystem namespace/policy that keeps FastAPI away from project directories, `/run/user/UID`, and all Docker sockets.
- A separately owned broker policy and receipt/ticket trust bootstrap, plus replay/revocation state.

**Recommendation:** do not authorize the privileged PoC yet. First produce a concrete, desktop-specific session-to-Wayland handoff design and decide the project-read/exfiltration policy. Then obtain explicit authorization for a bounded, reversible PoC that proves (a) the service UID and namespace, (b) root-derived session registration and logout teardown, (c) a native dialog through only the narrowly supplied Wayland endpoint, and (d) app-to-helper peer-credential checks—without project access, file writes, Docker, database migration, or persistent activation. A dialog that merely appears is not sufficient evidence.

## Final verification

- The only intended worktree addition is this report.
- Branch and existing commits are unchanged; the comparison against `b1c4add` showed only the two previously added audit documents.
- No system configuration, account, group, service, database, or application code was changed.
- No service was started or stopped.
- No Docker daemon was contacted.
- No database was opened, queried, migrated, or modified.
- No project tests or commands were run.
- Existing audit reports and commits were left untouched.
