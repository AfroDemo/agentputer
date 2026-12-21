# Phase 4: GNOME Wayland handoff and project-read security

**Assessment date:** 2026-12-21
**Verdict:** **NO-GO; do not authorize a helper PoC**

## 1. Executive verdict

The two blockers remain unresolved. This host exposes useful evidence for a GNOME 46-specific investigation, but no stable, documented interface was found that binds a root supervisor to the exact GNOME compositor endpoint for one logind session.

The local evidence is significant:

- logind identifies the active Wayland session and its session-scoped launcher processes.
- `GetSessionByPID` maps the GDM and `gnome-session` processes to that session, but does **not** map the actual `gnome-shell` compositor PID.
- GNOME Shell is instead running as a service of the per-UID systemd user manager. Its cgroup and service environment do not contain a logind session ID.
- The kernel can currently associate the Wayland listening socket with the GNOME Shell process by its open socket inode. That is a useful diagnostic correlation, not a documented session-to-socket contract.

A version-pinned GNOME-specific component could be explored later, but it would rely on GNOME Shell/session-manager implementation details and require ongoing compatibility and security maintenance. A GNOME Shell extension could avoid a separate Wayland connection by rendering the prompt inside GNOME Shell, but extensions have broad access to shell internals and are not a narrow approval boundary. Neither option has been implemented or tested.

Project-read policy is a separate product decision. If FastAPI receives file content, a compromised FastAPI process can disclose it. If browser JavaScript receives it, compromised browser JavaScript can disclose it. If content is sent to Puter, the provider receives it. Project grants and exclusions can limit the amount exposed; they cannot make content confidential from a component that is authorized to receive it.

**Recommendation:** keep Phase 4 NO-GO. Do not start a helper, native-dialog, or database PoC. Decide first whether the coding agent is permitted to expose explicitly granted project content to the browser/model provider and whether the project-read authority should be moved entirely outside FastAPI. Treat the GNOME-specific integration as a possible redesign requiring explicit support and maintenance approval, not as evidence that the current helper architecture is sound.

## 2. Current environment and evidence

Evidence labels used below:

- **Verified local fact:** inspected host, process, filesystem, configuration, or repository state.
- **Documented capability:** documented by the linked platform API, but not demonstrated as a complete security boundary here.
- **Proposal:** an architecture that would require implementation and security validation.
- **Unproven:** the available read-only evidence cannot establish the property.

### Host and graphical session

| Item | Verified local observation |
|---|---|
| OS / kernel | Ubuntu 24.04.5 LTS; Linux `7.0.0-44-generic` |
| GNOME / compositor | `gnome-shell` 46.0; `libmutter-14-0` / Mutter 46.2 |
| Session stack | GDM3 46.2; `gnome-session-bin` 46.0 |
| systemd / logind | systemd 255.4 (`libsystemd0` 255.4) |
| Active logind session | Session `2`, UID 1000, seat0, `tty2`, local, class `user`, type `wayland`, `Active=yes`, `State=active`, `LockedHint=no`; leader PID 3982; unit `session-2.scope` |
| GNOME Shell | PID 4234, UID/GID 1000:1000, main PID of `org.gnome.Shell@wayland.service` |
| Other session processes | GDM session worker 3982, `gdm-wayland-session` 4112, and `gnome-session-binary` 4117 are in `session-2.scope` |
| User manager | PID 3996 under `user@1000.service`; user manager state reports `Linger=no` |

The process-to-session lookup was read-only. logind `GetSessionByPID` returned the session object for PIDs 3982, 4112, and 4117. It returned “does not belong to any known session” for the systemd user manager (3996), GNOME Shell (4234), and FastAPI (693460).

GNOME Shell's cgroup is:

```text
/user.slice/user-1000.slice/user@1000.service/session.slice/org.gnome.Shell@wayland.service
```

The installed, root-owned `/usr/lib/systemd/user/org.gnome.Shell@wayland.service` has `ConditionEnvironment=XDG_SESSION_TYPE=%I`, `Slice=session.slice`, `PartOf=gnome-session-initialized.target`, `Restart=no`, and `ExecStart=/usr/bin/gnome-shell`. It is not in `session-2.scope` and has no direct `BindsTo=session-2.scope` dependency. These are local package implementation details, not a logind API contract.

The GNOME Shell process has `XDG_SESSION_TYPE=wayland` and `XDG_RUNTIME_DIR=/run/user/1000`. The systemd **user manager** environment contains `XDG_SESSION_TYPE=wayland`, `XDG_RUNTIME_DIR=/run/user/1000`, `WAYLAND_DISPLAY=wayland-0`, and `DISPLAY=:0`, but no `XDG_SESSION_ID`. FastAPI PID 693460 is in a VS Code app scope under the user manager and inherits `HOME`, `DISPLAY`, `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, and `XDG_SESSION_TYPE`. The D-Bus address value was not printed.

The runtime directory `/run/user/1000` is mode `0700`. Its Wayland socket `/run/user/1000/wayland-0` is mode `0775`; its D-Bus socket `/run/user/1000/bus` is mode `0666`. The parent directory prevents a different UID from traversing to either socket, but a helper running as UID 1000 can access the broader per-user runtime directory and bus. `ss -xlpn` showed the Wayland listener at `wayland-0` owned by `gnome-shell` PID 4234, FDs 50 and 51; both FDs resolve to socket inode 27112. This is a live kernel/process correlation, not proof that logind considers PID 4234 part of session 2.

### Application, permissions, configuration, and Git

FastAPI PID 693460 was revalidated as UID/GID 1000:1000 with supplementary groups including Docker 983, sudo 27, and ollama 984. `CapEff` was zero, `CapBnd` was non-empty, and `NoNewPrivs` was zero. No `puter-lab-app` identity, helper, broker, or application service was established by this assessment.

The merged logind configuration showed no session-to-compositor setting; the only active value observed was `InhibitDelayMaxSec=30`. The inspected `/etc/gdm3/custom.conf` contained only section headers and no active setting. GNOME Shell's installed unit and the Ubuntu session definition were inspected read-only. No configuration was changed.

The repository is on `/media/afrodemoz/Zengwe`, filesystem type `fuseblk`, mounted with `allow_other`. The repository, application directory, application source files, and audit reports report mode `0777` and root ownership. A previous targeted `chmod 644` attempt on the prior audit report left its mode at `0777`. Do not treat this workspace as a secure service installation or infer enforceable ownership from `stat` alone. A future service would require a separately installed code/dependency tree on a filesystem where restrictive ownership and modes are effective and verified.

Git is still on `main` at `8200951124fba7cea00bd6e27fdda765b13d4fad`, reported 10 commits ahead of the local `origin/main` tracking ref. No fetch was performed. At the start of this assessment, the only worktree entry was the prior untracked report [`20261221-2010-phase-4-app-identity-and-desktop-ipc-design.md`](./20261221-2010-phase-4-app-identity-and-desktop-ipc-design.md); it was not modified. The new report is the only intended addition for this assessment.

The database was not opened or queried. Only its path, file/directory metadata, and the absence of `-wal`/`-shm` sidecar paths were checked. No project tests or commands were run, and no Docker daemon was contacted.

## 3. GNOME session-to-Wayland endpoint findings

### What platform interfaces provide

**Documented capability:** `org.freedesktop.login1` exposes `ListSessions`, session objects and properties (including UID, seat, type, active/state, and lock hint), `GetSessionByPID`, and `SessionNew`/`SessionRemoved` notifications. The current session object also exposes `Lock` and `Unlock` signals. A root supervisor can use logind as an authoritative source for session existence, activity, and lifecycle; it can revoke a generation on removal, inactivation, or lock.

**Important limit:** the documented logind interface does not return the Wayland socket path or a compositor PID associated with a session. In this environment, logind could map the session manager processes to the session, but not the GNOME Shell process that owns the listening socket.

**Documented systemd behavior:** `user@UID.service` is a systemd user manager instance keyed by UID. A user's user services are distinct from session `.scope` processes and can be shared across that user's login sessions. The local GNOME Shell service is a user-manager service; its `session.slice` is not the logind `session-2.scope`.

**Documented GNOME/Mutter APIs:** GNOME Shell's local man page describes starting a Wayland compositor and selecting a display name; it does not specify a supported API to discover the endpoint of a running shell. Mutter's public `Meta.WaylandCompositor` API exposes `meta_wayland_compositor_get_wayland_display()` returning a `wl_display*`, not a documented logind session identifier or client socket path. GNOME Shell extensions execute within the shell and can access or modify internal Shell code, making a shell extension part of the approval TCB rather than a narrow external UI client.

References:

- [systemd-logind D-Bus interface](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)
- [systemd user manager model](https://www.freedesktop.org/software/systemd/man/latest/user@.service.html)
- [Mutter `Meta.WaylandCompositor`](https://gnome.pages.gitlab.gnome.org/mutter/meta/class.WaylandCompositor.html) and [`get_wayland_display()`](https://gnome.pages.gitlab.gnome.org/mutter/meta/method.WaylandCompositor.get_wayland_display.html)
- [GNOME Shell extension architecture](https://gjs.guide/extensions/overview/architecture.html)
- [XDG Desktop Application Autostart Specification](https://specifications.freedesktop.org/autostart/latest/)
- Local docs inspected: `/usr/share/man/man1/gnome-shell.1.gz`, `/usr/share/man/man5/systemd.socket.5.gz`, and the installed GNOME Shell user unit.

### Candidate handoff designs

| Candidate | What it could establish | Unresolved boundary |
|---|---|---|
| Trust `WAYLAND_DISPLAY` from FastAPI or `systemctl --user show-environment` | Finds a likely socket name on this host. | **Reject.** App-supplied values are untrusted; the user-manager environment is per UID, has no session ID here, and is not a session authentication mechanism. |
| Root manager uses logind, then queries `org.gnome.Shell@wayland.service` `MainPID` and `/proc` socket FDs | On this host, it could correlate one active Wayland session, the current user-unit MainPID, and the Wayland listener inode. | **Unproven/implementation-dependent.** logind does not map that MainPID to the session. This depends on the Ubuntu/GNOME unit name, cgroup placement, service lifecycle, and a live `/proc`/socket correlation. It is not a documented GNOME session-to-endpoint API and may break across GNOME/systemd updates. The user manager is shared by UID, so it does not resolve concurrent sessions. |
| Root-owned GNOME session component launched in `session-*.scope` | A component launched directly by GNOME session startup might inherit a logind session scope; logind can map PIDs that remain in that scope. The existing `gnome-session-binary` PID is mapped. | **Testable only as a GNOME-specific integration; inheritance is untested.** The component still needs a trustworthy way to identify the compositor socket. The XDG autostart specification permits a user-level file to shadow/disable a system-wide entry, so plain autostart is not an enforcement mechanism. GNOME `RequiredComponents` or other packaged session integration is more controlled but GNOME-specific and must be maintained. |
| Root-managed GNOME Shell extension displays the prompt inside Shell | Avoids giving a separate process a Wayland socket; Shell itself is the graphical session and can render its own UI. | **Alternative architecture, not approved.** The extension has broad access to Shell internals and window/session state; it becomes part of the trusted approval authority. GNOME Shell extension APIs and internals have release-specific compatibility risk. Root installation/enablement, extension lockdown, request IPC, and resistance to same-UID interference are not established. |
| Treat `wayland-0` as a stable convention and bind-mount it into a helper namespace | Could expose one pathname without making the whole runtime directory visible. | **Reject as an authentication method.** A socket path is mutable by its owner and can race between validation and bind/mount. A supervisor would need to tie the socket inode to an independently authenticated compositor PID and ensure the helper verifies the server peer. The mount/namespace behavior and toolkit dependencies were not tested. |
| Pass a connected Wayland FD | Avoids giving the helper a pathname into `/run/user/1000`. | **Not demonstrated.** Passing a listening socket FD is not equivalent to a connected Wayland client connection. A component must create and safely transfer a live client connection or proxy it; that component becomes part of the trusted protocol path. No connection or experiment was made. |

The current GNOME Shell user unit is `Restart=no`; its `ExecStopPost` unsets display environment variables when the unit exits. These details do not by themselves guarantee root-supervisor teardown on lock, compositor restart, user-manager restart, or logout. The supervisor would need to reconcile logind state after every restart, revoke the session generation on lock/inactivation/removal, detect compositor PID/socket-inode changes, cancel pending UI requests, and reject old approvals. None of this is implemented or tested.

### Conclusion on endpoint authenticity

There is a **testable, version-pinned correlation hypothesis** on this exact Ubuntu/GNOME stack: require one eligible session, observe the root-owned GNOME Shell unit's MainPID, match its open listening socket inode to the runtime socket, and verify the compositor peer after connection. The observed facts make this more concrete than guessing `wayland-0`.

It is **not a credible, stable platform-supported session-to-endpoint contract** under the requested trust standard. The compositor PID is not mapped by logind; the service is in a per-UID manager; the standard API does not expose a session ID or endpoint association; and the observed bridge relies on vendor unit/cgroup behavior. A GNOME Shell extension could remove the endpoint handoff, but it changes the architecture and expands the trusted component. Therefore the external same-UID helper launch architecture remains NO-GO. If the project is unwilling to own GNOME-specific integration and its upgrade/security burden, abandon this helper architecture rather than trusting user-manager environment or weakening the boundary.

## 4. Project-read data flow and existing limits

The current source path is:

```text
Project file
  -> FastAPI ProjectFilesystem
  -> POST /api/tools/execute response
  -> browser agent history/tool message
  -> Puter.js ai.chat(history)
  -> persisted conversation message in FastAPI/SQLite
```

`agent.mjs` invokes `/api/tools/execute`, appends the returned tool result to the conversation history, then makes the next `puter.ai.chat()` call from browser JavaScript. The browser also persists conversation/tool messages through FastAPI. Thus file contents can be held by FastAPI, browser JavaScript, the application database, and the selected model/provider.

Current code does provide useful bounds: default file size is 256 KiB; directory listings cap at 500 entries; search scans at most 5,000 files and returns at most 100 matches; tool results cap at 600,000 characters. Name/path exclusions include `.env`, `.ssh`, cloud credential directories, private-key extensions, and names matching `*credential*` or `*secret*`. Custom exclusions come from `PUTER_LAB_EXCLUDE`.

These are application-level controls, not protection from a compromised FastAPI process: the same process owns the filesystem access and supplies the exclusion configuration. No semantic secret detector or complete classification of file contents was found. Name/pattern rules cannot identify every secret in source code, logs, test fixtures, renamed files, encoded content, generated artifacts, or arbitrary documents.

Relevant source: [`app/filesystem.py`](../../app/filesystem.py#L18), [`app/config.py`](../../app/config.py#L11), [`app/main.py`](../../app/main.py#L957), [`app/static/agent.mjs`](../../app/static/agent.mjs#L197), and [`app/database.py`](../../app/database.py#L377).

## 5. Project-read architecture comparison

| Design | Benefit | What it does **not** protect |
|---|---|---|
| **A. Helper-mediated reads** | Helper can own a project grant, enforce root-relative paths, reject symlinks/escapes, apply exclusions, limit read volume, and audit each read. FastAPI need not have direct filesystem permission. | Once content is returned to FastAPI, a compromised FastAPI process can retain, query, log, or disclose it. If read results are persisted in its database, past reads remain exposed. The browser and provider also receive content sent onward. |
| **B. Model-facing orchestration outside FastAPI** | A separate trusted component can receive helper reads and run the tool loop while FastAPI sees only status, hashes, or redacted metadata—**if no content or tool result crosses back through FastAPI**. This can materially reduce the FastAPI compromise impact. | The orchestrator becomes trusted and must have its own identity, code integrity, IPC, logging, crash/restart, and grant lifecycle. If it returns file content to the browser or FastAPI, those recipients can disclose it. Puter authentication must remain in a supported Puter.js/User-Pays environment; do not solve this by copying/storing private user tokens in a Python service. Whether an independent desktop/webview runtime supports the required Puter SDK flow is unverified. |
| **C. Browser-mediated reads** | A native-messaging extension/host or carefully authenticated local bridge could deliver helper read results directly to the browser without exposing them to FastAPI. FastAPI could store only opaque request IDs and non-content status. | Compromised page JavaScript can read and disclose data delivered to that page. Browser extensions with relevant permissions and local clients may also observe it. Puter receives any content included in prompts/tool history. Browsers cannot directly open an AF_UNIX socket from ordinary page JavaScript, so a bridge adds another trusted component and authentication boundary. |
| **D. Restricted project-read grants** | Explicit project selection, helper-owned grant IDs, path allowlists, secret-path denials, per-turn/file/byte budgets, file-size caps, expiry/revocation, and audit reduce accidental over-reading and limit blast radius. | A compromised recipient can disclose all content it is permitted to receive. Pattern exclusions and content scanners have false negatives; no denylist proves that arbitrary content contains no secret. A project-level grant may allow an attacker to enumerate all readable files unless the helper imposes narrower limits. |

No product policy is selected here. The owner must explicitly decide whether project-level read access is acceptable, whether individual folders/files need separate grants, whether every read requires native approval or a bounded project grant is sufficient, what content may be sent to a provider, and what history may be persisted. “The user selected a project” is not equivalent to approving disclosure of every byte in it to an external model.

## 6. Threat-model comparison

| Threat | A. Helper returns to FastAPI | B. Separate trusted orchestrator | C. Browser-mediated | D. Restricted grants |
|---|---|---|---|---|
| Compromised FastAPI | Can disclose every returned read and issue repeated allowed reads. | Reduced only if it cannot access content, control the orchestrator, or influence its grant; otherwise no improvement. | Can be excluded from read data if no copy passes through its API/database. | Limits scope/volume but does not hide permitted reads from FastAPI. |
| Compromised browser JavaScript | Can misuse exposed API and falsify review UI. | Depends on whether the browser receives content or controls the agent; if it does, it can disclose it. | Can disclose every read delivered to the page/extension bridge. | Can disclose allowed content it receives. |
| Malicious/compromised model or provider | Receives project text sent in `ai.chat`; may retain or misuse it. | Same for content sent to that provider. | Same; browser placement does not protect data from the provider. | Reduces what is sent but cannot eliminate disclosure of allowed content. |
| Other processes running as UID 1000 | Can generally read user-owned project files directly and may access the same Wayland/runtime resources. | Separate service identity helps only for the orchestrator's own state; it does not revoke the interactive user's normal file authority. | Browser/profile and user-session resources remain exposed to same-UID software according to OS policy. | Restricts the agent's grant, not the interactive user's other processes. |

If the threat model includes malicious software already running as the interactive user, a helper running under that same UID cannot enforce confidentiality of ordinary user-owned project files against it. The separation described here primarily isolates a distinct FastAPI UID from the desktop account; it does not sandbox the desktop account itself.

## 7. Combined architecture and trust boundaries

The diagram distinguishes three read-placement options; only one should be selected. The current disclosure path is marked `CURRENT`.

```text
                            External Puter provider
                             ^ receives sent context
                             |
                       Puter.js ai.chat()
                             ^
                             | (A/C: project content)
                             |
 Browser / web page --------+----------------------------+
  - JavaScript is untrusted                               |
  - browser authentication                                |
  - extensions/local clients are additional risks         |
       |                                                   |
       | loopback chat/status/proposal metadata            |
       v                                                   |
 FastAPI: dedicated UID (future)                           |
  - private history DB                                     |
  - no home/project/Wayland/D-Bus access                   |
  - must not receive source content in B/C                |
       |                                                   |
       | fixed bounded AF_UNIX request/status RPC          |
       v                                                   |
 Root-controlled session supervisor                       |
  - logind session lifecycle                              |
  - fixed executable; no app-selected env/session         |
  - GNOME endpoint association: UNPROVEN                   |
       |                                                   |
       v                                                   |
 Desktop helper / GNOME-specific UI component              |
  - interactive session, independent native confirmation  |
  - helper-owned project grant and path policy             |
       |                                                   |
       +---- approved file operation                       |
       |                                                   |
       +---- one-use signed execution ticket ---> Broker   |
                                                - separate UID
                                                - validates scope,
                                                  generation and replay

 CURRENT (A) disclosure path:
 Project -> FastAPI -> Browser -> Puter, with tool results also
 persisted to FastAPI/SQLite.

 B alternative:
 Project -> helper -> separate trusted orchestrator -> Puter SDK;
 FastAPI receives metadata only. Browser/SDK credential handling
 remains a required trust-boundary design.

 C alternative:
 Project -> helper -> browser-native bridge -> browser -> Puter;
 FastAPI receives metadata only. Compromised browser/provider still
 sees any delivered content.
```

FastAPI bypasses the intended controls if it retains direct project filesystem access, if its identity can traverse `/run/user/1000`, if the helper trusts app-supplied session/display values, or if the helper treats an app DB `approved` status as authorization. Even with correct IPC, returning read data to FastAPI closes the confidentiality boundary for that data. The root supervisor must not become a generic command launcher or accept caller-controlled executable, arguments, session IDs, or environment.

## 8. Acceptance criteria and current status

| Criterion | Status | Measurable evidence required |
|---|---|---|
| Session-to-Wayland endpoint authenticity | **Unproven** | Root-derived session ID and active state; independently tied compositor PID; live socket inode/path tied to that PID; helper verifies connected server credentials. No values accepted from FastAPI or user-manager environment. Current `GetSessionByPID` does not identify GNOME Shell. |
| Lifecycle and revocation | **Documented but untested** | Observe logind inactivation, `LockedHint`/Lock/Unlock, `SessionRemoved`, compositor exit/restart, and supervisor restart. Each must close the endpoint, cancel prompts, revoke grant generation, stop helper descendants, and make old receipts/tickets fail. |
| Multiple-session ambiguity | **Failed as an implemented control** | With zero or more than one eligible session, no prompt or operation. With one session, prove the exact mapping. Exercise inactive/fast-user-switch sessions and concurrent seats; none were exercised. |
| FastAPI filesystem/session isolation | **Failed today** | Current process runs as UID 1000 with Docker/sudo groups and direct project access. Future runtime tests must show project/home/runtime/D-Bus/Wayland/Docker paths and descriptors unavailable to the dedicated app UID. Installation must be on a filesystem where restrictive modes actually take effect. |
| Project-read scope/disclosure | **Failed as a confidentiality boundary; limits documented** | Decide the recipient policy. Verify helper-side root confinement, exclusion and budget behavior, revocation, and audit. Demonstrate that FastAPI cannot receive content for B/C. A recipient holding content must be explicitly trusted to disclose it. |
| Native approval independence | **Failed today** | Modify/forge browser state and app DB statuses; no file changes may occur until helper revalidates the exact operation and user confirms natively. Every file batch and command requires native review. |
| Broker ticket validation/replay | **Failed today** | Broker accepts only helper-authenticated, scoped, unexpired tickets bound to current session/grant/operation hash, consumes each ticket once, and rejects stale generations/replay independently of FastAPI. |
| Provider disclosure | **Product decision required** | Enumerate exactly what data is sent to the configured provider and obtain explicit owner acceptance. Local IPC cannot retract information after the provider receives it. |

## 9. Remaining blockers and failure conditions

Maintain NO-GO if any of these conditions holds:

1. The endpoint is selected from FastAPI environment, browser session claims, a user-manager environment variable, or an unchecked pathname.
2. The system cannot bind the compositor socket to a specific logind session using a maintained, trusted integration.
3. GNOME Shell's per-UID service is assumed to identify a specific session without checking session cardinality and lifecycle.
4. A user-manager restart, lock/unlock, compositor restart, session switch, or logout can leave a stale helper endpoint, prompt, grant, or ticket.
5. The helper is assumed to protect content after returning it to FastAPI, browser JavaScript, or the model provider.
6. Exclusions or a secret scanner are represented as proof that no secret can be read.
7. The service runs from the current `fuseblk` workspace, or an application DB status can authorize a write/command.
8. A separate model-facing orchestrator cannot preserve supported Puter.js/User-Pays authentication without transferring private tokens to an untrusted backend.
9. A root-managed GNOME extension is treated as a narrow UI widget rather than security-critical code with access to Shell internals.

## 10. Recommended next step and final verification

1. Keep the external same-UID helper and Phase 4 at **NO-GO**. The host facts do not establish a stable supported session-to-Wayland contract.
2. Make the project-read product decision explicitly: either accept that the component running Puter orchestration sees and can disclose granted content, or move model/tool orchestration to a separate trusted runtime and ensure FastAPI never receives file contents/tool results. Preserve Puter authentication in a supported client environment.
3. If continuing with GNOME, decide whether to support a root-owned GNOME session component/extension as a maintained, version-specific security component. Review its privilege and update model before considering a narrowly authorized PoC. If that maintenance burden is unacceptable, abandon the external helper architecture rather than trust the user manager or weaken the session boundary.
4. Only after those decisions, define acceptance tests for the endpoint mapping, session teardown, multi-session refusal, data-flow non-disclosure to FastAPI, and independent helper/broker authorization. A dialog appearing is not a pass.

Final verification:

- Branch and HEAD remain `main` / `8200951124fba7cea00bd6e27fdda765b13d4fad`.
- The prior untracked audit report was not modified. This file is the only intended addition for this assessment.
- No application code, tests, users, groups, permissions, ownership, database, system configuration, or services were changed.
- No helper was launched; no graphical session was modified.
- No Docker daemon was contacted.
- No project tests, model commands, database queries, or database copies were run.
- Process environment inspection printed only an allowlist of non-secret variable names/values; the D-Bus address value was not exposed.
