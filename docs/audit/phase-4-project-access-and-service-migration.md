# Phase 4: Project Access, Folder Selection, and Application Service Migration

**Status:** Assessment only; Phase 4 remains blocked  
**Assessment date:** 2026-12-21

## Recommendation

Run FastAPI as `puter-lab-app`, with no filesystem permission over the interactive user's home or selected projects. Add a small **desktop project-access helper** running as the interactive user. It owns folder selection and the only project filesystem access. The app talks to it through a narrowly scoped Unix-domain socket and opaque project-grant IDs.

The helper must provide project-relative operations, not a general file or shell API. It validates every request against a user-selected grant, the current project-root identity, path rules, and the operation's expected file hash. It returns read data and bounded snapshots to the app; approved writes and undo requests are applied by the helper. The broker continues to receive only sanitized snapshots and remains separate from both project access and the app database.

Do not grant `puter-lab-app` ACLs over project trees, the user's home, or a broad shared directory. A socket ACL for the one helper endpoint is acceptable; it grants no direct project-file access.

This design preserves the current review workflow against model-originated requests, provided the app remains a trusted approval authority. It does **not** make a browser approval cryptographically independent of a compromised app process. If protection against app compromise is required, the helper must own an independent user-confirmation step for each write (for example, a native confirmation UI); that changes the UX and requires an explicit decision before implementation.

## 1. Current project lifecycle

1. **Selection:** the browser posts a path to `POST /api/project`; the UI also calls `POST /api/project/pick`. The picker is implemented inside FastAPI and starts `zenity` with fixed chooser arguments. It seeds the chooser from `Path.home()`. If Zenity is unavailable, the UI permits manual path entry.
2. **Root validation:** `validate_project_root()` expands `~`, resolves the path strictly, requires a directory, and checks that it can be scanned. The selected root is stored in canonical form.
3. **Project identity and persistence:** `save_selected_project()` retains the UUID only if the new canonical path exactly matches the saved path; otherwise it creates a UUID. The selected path and display name are stored in `app_settings`.
4. **Read access:** selected-project requests resolve the stored path and instantiate `ProjectFilesystem` in the FastAPI process. API routes expose the directory tree, file reads, search, and the browser-side model tool calls. The filesystem layer uses relative paths and descriptor-based no-follow opens, and applies configured exclusions including credential-related patterns.
5. **Proposal creation:** file-change tool calls are validated and converted to proposals. The database stores project path, operation path and absolute path, original/proposed content and hashes, modes, diff, and status. Proposal creation does not itself write the file.
6. **Approval and apply:** same-origin browser actions transition operations to approved under a process-local lock. The app requires the currently selected project's path to match the proposal path, revalidates the root, checks that the original file hash still matches (or that a create target remains absent), then applies operations atomically. Results and events are persisted; audit-write failures trigger attempted file rollback.
7. **Undo:** undo is also a same-origin action. It is allowed only for applied operations; the filesystem checks the current hash before restoring the original content, removing a created file, or restoring a deleted file. A later modification prevents undo from overwriting it.
8. **Move, disappearance, and permissions:** a missing, unreadable, or non-canonical path is treated as unavailable. Conversations remain in the database, but project operations fail until a valid project is selected. Re-selecting a different canonical path creates a new project UUID; the current model has no move-tracking identity.
9. **Restart and restore:** startup initializes the SQLite database. The selected path persists in settings; project and conversation routes revalidate it. Conversation records and proposal history are restored, but the project is unavailable if the old path cannot be opened.

Relevant implementation and test evidence:

- `app/main.py:238-260, 461-558, 560-630, 682-919, 920-962`
- `app/filesystem.py:156-192, 208-300, 547-565, 665-755, 756-1012`
- `app/database.py:20-157, 216-262, 264-320, 761-848, 949-1024`
- `app/config.py:5-9`
- `app/static/app.js:334-390, 1212-1295`
- `tests/test_filesystem.py:29-58, 161-198, 277-306`
- `tests/test_file_changes.py:13-125`
- `tests/test_conversations.py:79-101, 252-277`
- `tests/test_app.py:68-104`

### Current identity and desktop dependencies

- `Path.home()` determines the default SQLite directory (`~/.puter-ai-coding-lab`) and the initial Zenity chooser directory. Under a service account, both resolve to that service account's home, not the interactive user's.
- Project validation, reads, proposal generation, writes, and undo all run with the FastAPI process's OS identity. Current application-level root/path checks do not restrict that process's OS permissions.
- Zenity needs the interactive graphical session environment (display/Wayland and session services). A system service running as `puter-lab-app` cannot be assumed to inherit that session.
- The database stores absolute project paths in settings, conversations, and proposal records. Operation records also store absolute paths and file content needed for recovery/undo.
- The browser currently displays and submits a path. The path-entry flow must not become an unauthenticated way to grant the app arbitrary host access.
- The existing project boundary rejects symlinks during traversal, but an independent helper must also account for mount points, hard links, root replacement, and race-resistant path operations; do not assume the current exclusions are secret detection.

## 2. Project-access approaches

| Rank | Approach | Complexity and selection | Read, approved writes, and undo | Move, revocation, and path boundary | Decision |
|---|---|---|---|---|---|
| 1 | Desktop helper with explicit project grants and narrow RPC | Higher initial cost: helper lifecycle, versioned IPC, grant registry, and app client. The helper presents the chooser in the user's session. | Helper serves bounded reads/search and validates proposals; applies only the app-approved immutable operation and provides idempotent undo. | Revoke the grant in the helper. A moved or inaccessible root fails closed and needs re-selection. Helper validates each relative path, rejects traversal/symlinks and disallowed mount/link cases. | **Recommend.** Best balance of capability minimization and Phase 2–3 continuity. |
| 2 | Desktop portal plus helper handoff | High, desktop-specific integration. Portal gives the user a native selection flow, but a distinct app UID cannot simply reuse the user's session bus or document handle. | A helper still proxies reads and approved writes/undo; the portal alone does not give the app a durable API. | Portal grants may be revocable; moves require a new grant. The helper must still enforce path/root checks and avoid forwarding unrestricted handles. | Candidate chooser/grant mechanism inside the recommended helper, not a replacement for it. |
| 3 | Narrow filesystem ACL/bind grant to the app | Medium. A helper or administrator grants a selected tree; the app can browse it directly. Existing chooser must run in user session or be replaced. | Direct compatibility is easiest, but app has direct read/write authority; approval, hash checks, exclusions, and undo are entirely app-enforced. | ACL revocation and path replacement are operationally fragile. App must retain symlink/mount/path checks; the grant itself exposes all accessible files in that tree. | Reject as primary design: too much direct authority and no independent operation boundary. |
| 4 | Snapshot/import/export only | Medium-high. Requires bounded snapshot transfer, manifests, and export/apply workflow. A desktop chooser/grant is still needed to select the original project. | Excellent for isolated command reads. It does not preserve live browsing; returned diffs still need a separate helper apply/undo path. | Revoke by deleting snapshots; a moved original makes export stale and must be rejected. Snapshot validation limits path traversal but cannot replace root revalidation on apply. | Use for broker execution, not as the sole Phases 2–3 project-access mechanism. |

The helper may use the desktop portal internally if it can obtain and maintain a revocable grant for the selected directory. FastAPI must still use the helper's narrow interface and must not receive a portal session token, arbitrary file descriptor, or broad home-directory grant.

## 3. Recommended project-access architecture

```text
Interactive user session
  ├─ Browser UI ──> FastAPI (`puter-lab-app`)
  └─ Project Access Helper (interactive UID; chooser + grant registry + file operations)
                         ▲
                         │ restricted Unix-domain socket
                         │ peer UID = `puter-lab-app`
FastAPI ─────────────────┘
  ├─ app-owned SQLite database
  └─ sanitized snapshot stream ──> execution broker (`puter-lab-exec`)
```

### Grant and IPC design

- The helper is started in the interactive user's session. It invokes the native chooser itself, validates the selected root, creates an unguessable grant ID, and retains the canonical path and root identity in user-owned state. FastAPI cannot supply an arbitrary path to a `grant_project` RPC; the helper's chooser is the grant-creation authority.
- A selected grant is limited to one project root and an explicit operation set: status, bounded tree listing, file metadata/read, search, proposal validation, apply, undo, and sanitized snapshot export. Requests contain a grant ID and project-relative paths; no caller-supplied absolute path is accepted for file operations.
- The helper checks root identity and permissions on every operation. Use directory file descriptors and no-follow resolution; reject traversal, symlinks, non-regular files, disallowed mount crossings, and (unless explicitly justified) multiply-linked files. Recheck file hashes immediately before writes and use atomic replacement.
- Use a Unix-domain socket, not an unauthenticated loopback HTTP endpoint. Place it in a system-managed runtime directory whose traversal/socket permissions allow only the helper owner and the dedicated app identity. The app identity may receive access to this socket only; it receives no `docker` group membership and no project-tree ACL.
- Authenticate connections with `SO_PEERCRED` and require the expected app UID. Add bounded, versioned request schemas, request IDs, response size limits, and replay/idempotency handling for mutations. If a shared credential is added, it supplements peer credentials; it does not replace filesystem permissions.
- Do not expose the helper socket to the browser. The browser continues to call FastAPI; only the backend service client speaks helper IPC. Keep the helper interface incapable of arbitrary file access outside grants and incapable of process execution.
- A compromised app process can exercise its granted project operations and read the selected project. This is an intentional authority required for existing functionality; project-root confinement still prevents it from directly accessing unrelated paths. The helper does not establish that a browser click happened unless it owns an independent confirmation authority.
- The helper itself runs as the interactive user and therefore has that user's ordinary filesystem authority. Its narrow RPC limits what the app can request; it does not sandbox a compromised helper from the user's other files. Keep it small, separately packaged, free of FastAPI/app imports, and without shell/process-execution features.

### Project identity, revocation, and lifecycle

- Replace stored absolute paths as active authorization with a stable app `project_id` linked to an opaque helper `grant_id`; store only a display name/path hint if the UI needs it. Never authorize from a historical conversation or proposal path.
- The helper persists grant metadata under the interactive user's account with restrictive permissions. On helper restart it re-resolves and revalidates the selected root; it does not scan the home directory to rediscover moved projects.
- If the directory is moved or permissions change, mark it unavailable and fail closed. Require the user to select it again. A helper may preserve project identity on a re-selection only when it can reliably verify the same root identity; do not infer identity from a matching folder name or content. Cross-filesystem copies should be treated as new roots unless the user explicitly re-associates history.
- Revocation invalidates the grant immediately, prevents further reads/writes/snapshot exports, and marks linked conversations/proposals as unavailable for operations. Historical messages and audit records remain readable in the app database. No fallback to direct path access is allowed if the helper is stopped.
- On app restart, load the saved project ID and ask the helper for grant status. If the helper is not running or the user is logged out, retain conversation history but disable project access and show a clear unavailable state. Do not start a helper outside the user's desktop session just to keep Zenity available.

## 4. Approved writes and undo across the boundary

1. The helper grants a project; the app stores its ID and uses RPC for browsing and reading.
2. For a model edit, the app requests a proposal from the helper. The helper validates the tool schema/path/exclusions and returns the original content/hash, proposed content/hash, file mode, and diff. The app persists the proposal before displaying it.
3. The user reviews the exact proposal in the existing UI. Rejection is persisted by the app and makes no helper write request.
4. On approval, the app atomically transitions the operation set from `proposed` to `approved`, binds it to the conversation/project/proposal IDs and canonical batch hash, and submits one idempotent apply request. Preserve the existing all-or-rollback behavior for multi-operation approvals: validate the whole batch before writing; if an operation fails, roll back earlier operations and report any rollback failure explicitly.
5. The helper independently verifies the grant ID/root identity, operation allowlist, normalized relative paths, proposal/batch hashes, current original hashes (or create-target absence), symlink/mount/link policy, content limits, and operation IDs. It writes a durable intent and protected undo material to its own journal, then applies using descriptor-relative atomic writes. Journal states must distinguish prepared, applied, rolled back, and uncertain/interrupted batches.
6. The helper's protected journal retains enough original bytes, modes, hashes, created-directory information, and batch state to support idempotency, crash reconciliation, and undo even if the app DB is unavailable or compromised. Bound retention and storage; do not make the helper journal readable by `puter-lab-app`. The app persists the helper's result and audit event. If the app dies after application but before DB update, it queries by batch/operation ID; it must not blindly retry. The helper journal and current file hashes allow reconciliation.
7. Undo uses an explicit UI action and a new idempotent helper request. The helper verifies the current file still equals the applied hash (or is absent for delete undo), then restores its journaled original content/mode or removes the exact created file. A later user change blocks undo. Record undo success/failure in the app audit history.

The existing code has a process-local `RLock`, an app-DB transition, and an apply-then-audit recovery path. These do not coordinate multiple FastAPI processes or helper restarts. The migration must add operation IDs and durable helper idempotency; systemd should run one app worker until cross-process locking and recovery are proven.

**Approval trust boundary:** helper-side schema, path, root, and hash validation prevents a malformed or stale request from escaping the project or overwriting newer content. It does not independently prove a human approved the operation if the app can call apply directly. For MVP, explicitly trust `puter-lab-app` to enforce the existing browser approval. If that is not acceptable, require a helper-owned native confirmation or another independent approval authority before each write; an app-signed “approved” capability alone is not independent proof.

## 5. Folder selection and desktop behavior

- Keep a simple “Choose project” UI action, but have it request `choose_project` over helper IPC. The helper invokes Zenity (or a desktop portal chooser) in the interactive user's session and returns an opaque grant ID plus display metadata.
- Do not run Zenity from FastAPI after service migration. Do not accept an arbitrary path from the browser as a helper grant. If manual path entry is retained, the helper itself must present/confirm and validate that selection; it must not become a path-forwarding endpoint.
- The helper socket must be private to the app service identity and its owner; use peer credential checks and request authorization. Do not expose an unauthenticated local HTTP listener or place a bearer token in browser JavaScript.
- The user can revoke grants from the UI through a helper operation. Revoke must invalidate active helper handles and reject in-flight operations at the next safe boundary.
- Without an interactive login/helper, folder selection and project operations are unavailable. The application may still serve prior conversation history from its database. It must not impersonate a desktop session, use the app account's home as a substitute, or fall back to direct path access.

## 6. SQLite and app service migration

`database_path()` uses `PUTER_LAB_DATA_DIR` when configured; otherwise it resolves to `Path.home() / ".puter-ai-coding-lab" / "experiments.sqlite3"`. Startup calls `initialize_database()`, which creates the schema and sets `user_version`; current connections do not configure WAL. The system service must set one explicit app-owned data directory (for example `/var/lib/puter-ai-coding-lab`) with restrictive ownership/mode, rather than relying on whichever `HOME` is present.

Recommended migration sequence (not performed):

1. **Inventory and freeze:** identify the actual old DB/data directory and any SQLite sidecars; stop the old app and ensure no second instance is writing. Keep the original account's files untouched. Do not let the old and new service use separate copies concurrently.
2. **Consistent backup:** use SQLite's backup API to create a backup, then run `PRAGMA integrity_check` and `PRAGMA foreign_key_check` on both source and backup. Record a cryptographic checksum and a file/row-count inventory. Preserve an immutable rollback copy owned by the original user.
3. **Prepare destination:** create the approved app-owned data directory with owner `puter-lab-app`, no group/world access, and a fixed `PUTER_LAB_DATA_DIR` in the service definition. Copy/restore the verified backup; verify ownership, mode, database version, integrity, and representative conversation/proposal records before service startup.
4. **Migrate project references transactionally:** introduce project/grant IDs and a migration version. Map existing conversation and proposal project paths to historical project records without granting access to them. Keep old paths as historical metadata only if needed for audit; never automatically turn them into active grants. Preserve messages, file contents, hashes, proposal states, and event history. Operations that lack a verified current grant remain reviewable but cannot be applied or undone until the user reselects/re-authorizes the project.
5. **Cut over once:** start only the new systemd-managed app instance after the old one is stopped. Enforce a single app writer process and verify all current conversations, proposals, approvals, and undo records. There is no current cross-process app lock, so multiple workers are not approved for this migration.
6. **Rollback:** stop the new app before restoring the preserved database/configuration and old ownership. Keep the old copy unchanged until acceptance. If the new app has accepted writes after cutover, do not silently restore the stale old DB and lose them; preserve the new DB and plan a controlled export/reconciliation. Never run old and new instances against divergent copies and call them one history.

The migration must specifically preserve `project_path` associations and proposal fields (`original_content`, `proposed_content`, hashes, modes, status, events). New execution records stay in the app DB; the broker and desktop helper must not open it. No raw database copy while a writer is active.

## 7. Execution broker authorization refinements

The previous execution assessment proposes an app-signed, one-time capability. A valid signature proves only that the app key signed a payload; it does not prove that the payload is safe or that the user approved it. The broker must independently enforce:

- **Caller and audience:** expected Unix peer UID, protocol version, broker audience, and app identity. Never accept requests over the Docker socket/API.
- **Proposal binding:** exact schema/canonical payload hash, immutable proposal ID, one tool-call ID, conversation and project IDs, explicit approval state, and execution ID. Treat IDs as association data, not proof of safe behavior.
- **Independent approval:** a durable one-use approval ticket from a separately trusted user-approval authority if the threat model includes a compromised app. If the app remains the approval authority, document that assumption; do not claim cryptographic independent human approval.
- **Command policy:** broker-owned executable allowlist and per-executable argument grammar; reject shell strings, shell metacharacter expansion, arbitrary executable paths, unsupported flags, arbitrary env, mounts, image names, Docker options, and user-selected network settings. An app signature cannot expand this allowlist.
- **Image and snapshot:** fixed local image digest allowlist with pull disabled; independently validate snapshot digest, manifest, archive paths, file count/size/depth, types, symlinks/hardlinks, and project-root contents before staging.
- **Execution constraints:** fixed working directory inside `/workspace`; fixed environment; fixed read-only rootfs, mounts, network mode, capabilities, seccomp, no-new-privileges, and resource-policy profile selected by broker configuration, not values trusted from the capability.
- **Replay and duplicates:** expiry plus a cryptographically random nonce, durable consumed-nonce journal, unique execution ID, and durable operation state. A retry for an existing execution ID returns its recorded status and never starts a second command. A crash with uncertain state becomes interrupted; never replay.
- **Output and lifecycle:** bounded stdout/stderr and changed-file output, escaped/untrusted rendering, exact exit/timeout/cancel/termination results, and verified cleanup. Never treat model-supplied claims or container output as authorization.

The broker must bind the snapshot to the selected project/grant and approved proposal, but it should not receive the user's absolute project path or any project/helper socket. Command-produced file changes return through the app as ordinary proposals; the broker never writes back to the original project.

## 8. Risks and unresolved decisions

1. **Independent write approval:** decide whether the existing app-mediated approval is sufficient when FastAPI is trusted, or whether the helper must show a native confirmation for every write to remain safe after app compromise.
2. **Helper availability:** decide whether project access is intentionally unavailable while the interactive user is logged out. Recommendation: yes; keep history available but fail closed on project operations.
3. **Socket provisioning:** authorize the exact system-managed socket directory, owner/group/ACL, peer UID, and helper lifecycle. No app access to the user's entire runtime directory.
4. **Grant persistence and move semantics:** approve helper-owned grant metadata, how user re-selection maps a moved directory to existing conversation history, and whether cross-filesystem copies are new projects. Recommendation: no background scanning; require explicit re-selection.
5. **Path display and history migration:** decide whether historical absolute paths remain as audit metadata or are redacted after mapping. Either choice must preserve conversation/proposal identity and must never reactivate access by path alone.
6. **Current project-root policy:** decide whether mounts and hard-linked files are rejected. Recommendation: reject mount crossings and multiply-linked regular files unless a concrete project workflow needs them and a safe policy is tested.
7. **Project access code ownership:** decide whether the helper is a separate minimal service/package or an existing filesystem module moved behind an RPC boundary. Recommendation: keep the privileged helper small and independently testable; share only validation logic that can be audited without importing FastAPI or app DB code.
8. **Helper compromise and journal retention:** accept that a compromised helper has the interactive user's normal filesystem authority; approve its minimal code boundary, journal directory/permissions, retention, and recovery policy.
9. **SQLite cutover and rollback:** approve a maintenance window, fixed app-owned data path, backup retention, and a no-dual-writer cutover. No migration until tested against a copy.
10. **Desktop chooser implementation:** approve Zenity-in-helper versus portal-in-helper. Either must return an explicit selected grant and require no FastAPI desktop environment.
11. **Privilege and storage gates from the previous audit:** distinct service IDs, subordinate ID ranges, rootless daemon, private broker socket, and hard-quota-backed storage remain separately unresolved and still block Phase 4.

## 9. Staged implementation plan

1. **Approve trust and lifecycle decisions:** settle the eleven decisions above, especially the write-approval threat model, helper-unavailable behavior, project move/reselection, and database history retention.
2. **Design the helper contract:** define versioned RPC schemas, project-grant lifecycle, app peer authentication, read/search limits, operation idempotency, revocation, and helper audit records. Threat-model helper compromise separately.
3. **Prototype against copied data only:** test chooser handoff, restart behavior, permission denial, project move/revocation, traversal/symlink/mount/hardlink rejection, and no direct app access to the selected tree. Do not migrate the real database or configure system accounts.
4. **Migrate filesystem calls:** put all project reads, proposals, apply, undo, and snapshot generation behind helper RPC; update app persistence to use opaque project IDs. Keep command execution disabled.
5. **Migrate SQLite and service identity:** only after explicit admin authorization; verify backup, ownership, application initialization, conversations/proposals, rollback, and single-writer operation.
6. **Revalidate Phases 2–3:** run project browsing/search, read-only tool calls, approve/reject, stale proposal, multi-operation rollback, undo, restart, permission-change, revocation, and unavailable-helper tests. Do not claim parity until these pass.
7. **Re-run the rootless capability gate:** project access completion does not prove runtime isolation. Keep model-facing terminal execution disabled until all checks in the previous Phase 4 execution assessment pass.

## Approval required before any system changes

- Approve the desktop project-access helper as the selected-project authority and forbid direct project ACLs for `puter-lab-app`.
- Approve the helper's socket provisioning and the exact app UID allowed to connect.
- Choose whether file writes need helper-owned native confirmation to protect against a compromised app, or whether the app remains a trusted approval authority.
- Approve helper availability semantics, chooser implementation, move/reselection policy, historical-path retention, and helper-journal retention.
- Accept the helper's interactive-user filesystem authority as a trusted component and approve the helper's minimal process boundary.
- Approve a tested SQLite backup/cutover/rollback plan and destination data directory.
- Separately authorize the service accounts, subordinate IDs, packages, rootless runtime, and quota-backed storage described in the prior audit.

No system changes, installs, service changes, database migrations, or application edits were performed for this assessment. The report is based on source inspection; tests were not run.
