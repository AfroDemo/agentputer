# Phase 4: Trusted Session Launch and Wayland Handoff Design

**Assessment time:** 2026-12-21 19:58 +03:00
**Scope:** Read-only design investigation. No helper, dialog, service, or credential transition was launched.
**Executive verdict:** **NO-GO** for the current same-UID helper launch architecture, privileged proof-of-concept, or Phase 4 implementation.

## 1. Executive verdict

There is a documented route to identify and supervise a logind session: a root-owned supervisor can consume logind's system-bus events, validate the session object, and bind a per-session service to that session's systemd scope. systemd documents `BindsTo=` with `After=` for a dependent unit and cgroup-wide service termination.

That does **not** establish the whole requested boundary:

- logind reports the session type and scope, but not a Wayland socket path or a trusted display environment;
- on this host the Wayland compositor is a per-user systemd service, outside the graphical session scope, and the session's PAM-launched processes do not contain `WAYLAND_DISPLAY`;
- the only observed `WAYLAND_DISPLAY` value comes from the shared user manager environment, which is not an authenticated per-session source;
- FastAPI and the proposed helper currently share UID 1000. Group dropping does not isolate their ordinary access to user-owned sockets or make UID-based IPC credentials distinguish them.

Therefore the present evidence does not justify installing a temporary service. Keep Phase 4 **NO-GO**. Stop pursuing the current same-UID app/helper trust boundary. A future design may retain a helper running as the interactive user only after FastAPI runs as a separate service identity and a desktop-specific, root-validated Wayland endpoint handoff is designed. If that handoff cannot be tied to the exact active logind session without exposing the session bus or entire runtime directory, abandon this helper launch architecture.

## 2. Reconciled Git state

### Baseline before this report

| Item | Observed state |
|---|---|
| Branch | `main`, tracking local `origin/main`; branch reports **ahead 9**. This compares against the existing local remote-tracking ref only; no fetch was performed. |
| HEAD | `b1c4addcbe2310051eecb4122c24fe1260f9e33b` (`feat(ui): enhance model picker and modernize shell layout`) |
| Local `origin/main` ref | `1c59d89caa2ca3c658adac4d7f5ce6d9307a4e2c` |
| Staged changes | None |
| Existing worktree change | One untracked prior assessment: `docs/audit/20261221-1948-phase-4-desktop-helper-isolation-feasibility.md` |
| Target reference | `5b91d6db80d1a8d4b481d0df7c40736e359c48f2` exists and is an ancestor of HEAD. |

### Commits after `5b91d6d` through HEAD

The six intervening commits are:

1. `ce40df5bfbe48049ca7a724f6196e97e63fd36c9` — `docs: add documentation directory`
2. `ceece8cc9e92a4a8748fa279d8df5c3286b75f00` — `refactor(ui): redesign shell layout and modernize styling`
3. `a08a210bbfbcb73d4df8be74b56bd8a3a58f270f` — `docs(audit): add phase 4 project access and service migration assessment`
4. `5d37213f94d3eb438a62b465d49ce290e54b91a1` — `docs(audit): document independent approval authority for phase 4`
5. `5c70e26487766380a6d715994ab3cd3681859d4e` — `docs(audit): add credential isolation and browser verification docs`
6. `b1c4addcbe2310051eecb4122c24fe1260f9e33b` — `feat(ui): enhance model picker and modernize shell layout`

The aggregate commit diff from the earlier reference adds audit/implementation documentation and changes the frontend shell (`app/static/app.js`, `index.html`, and `styles.css`). The history explains the HEAD discrepancy; no history operation was needed. Existing commits remain untouched. This assessment adds one report; the earlier untracked report was already present at baseline.

## 3. Verified local environment and evidence classes

### Verified host facts

- systemd/logind is version `255.4-1ubuntu8.19`.
- `loginctl list-sessions` reports one current session: ID `2`, UID `1000`, local seat `seat0`, active, non-remote, `Type=wayland`, `Class=user`, `State=active`, scope `session-2.scope`, leader PID `3982`.
- The logind session object reports `Service=gdm-password`, `User=1000`, `Remote=false`, `Seat=seat0`, `Scope=session-2.scope`, `Leader=3982`, `Type=wayland`, `Active=true`, and `State=active`. Its `Display` property is empty. The object interface has no `WAYLAND_DISPLAY` property.
- The session leader is `gdm-session-worker`; the GDM Wayland launcher (PID 4112) and `gnome-session-binary` (PID 4117) are in `session-2.scope`. Their filtered process environments contain `XDG_SESSION_ID=2`, `XDG_SESSION_TYPE=wayland`, `XDG_RUNTIME_DIR=/run/user/1000`, and the session-bus address, but not `WAYLAND_DISPLAY`.
- The compositor is GNOME Shell PID 4234. It listens on `/run/user/1000/wayland-0`, confirmed by read-only socket listing. Its cgroup is `/user.slice/user-1000.slice/user@1000.service/session.slice/org.gnome.Shell@wayland.service`, not `session-2.scope`; its filtered environment also has no `WAYLAND_DISPLAY`.
- The user manager environment contains `WAYLAND_DISPLAY=wayland-0`, `XDG_RUNTIME_DIR=/run/user/1000`, and `XDG_SESSION_TYPE=wayland`, but no `XDG_SESSION_ID`. The system manager environment has none of these display variables.
- `/run/user/1000` is mode `0700`; the Wayland socket is owned by UID/GID `1000:1000`, mode `0775`. The user session bus socket is mode `0666` under that private runtime directory.
- The active `session-2.scope` has no `BindsTo=` or `PartOf=` relationship of its own to a proposed helper (none exists). `user@1000.service` is active and is a distinct, per-user cgroup from the session scope.
- Current FastAPI runs as UID 1000, the interactive user's UID. Consequently Unix-socket peer credentials would identify FastAPI and a helper running as UID 1000 as the same user.

### Documented capabilities

- Local `pam_systemd(8)` documents creation of a systemd scope per login session and initialization of `XDG_SESSION_ID`; it also documents that concurrent sessions share `/run/user/$UID` and the user manager runs outside individual session resource limits.
- Local and upstream `org.freedesktop.login1` documentation provides `SessionNew`/`SessionRemoved`, session lookup and session properties. The local object exposes `Active`, `State`, `Type`, `Class`, `User`, `Seat`, `Scope`, and `Leader`.
- Local `systemd.unit(5)` documents `BindsTo=` plus `After=` to stop a dependent unit when its bound unit becomes inactive. Local `systemd.kill(5)` documents `KillMode=control-group`, termination timeout, and the default final `SIGKILL`.
- Local `systemd.exec(5)` documents capability bounding, `NoNewPrivileges=`, and per-unit path bind mounts. These are configuration mechanisms, not evidence that a Wayland socket bind or this helper works.
- XDG Desktop Portal documentation describes FileChooser as a user-mediated file-access/selection portal. It is not a generic confirmation dialog for arbitrary diffs or command details.

### Untested proposals

No systemd unit, PAM configuration, portal policy, endpoint proxy, or helper was created or exercised. All process handoff, UI, IPC, socket isolation, logout, and ticket behavior below remains a proposal, not a passed acceptance test.

## 4. Trusted session-discovery proposal

If work continues under a redesigned identity boundary, use a small root-owned session supervisor—not FastAPI—as the only component allowed to activate the helper:

1. The supervisor connects to the **system** D-Bus and subscribes to logind `SessionNew`, `SessionRemoved`, session `PropertiesChanged`, and seat active-session changes. Subscribe before taking a `ListSessions()` snapshot; reconcile again after bus reconnect to close event/snapshot races.
2. For each candidate, query the logind session object rather than trusting a session ID or environment supplied by an application. Require the configured UID, `Class=user`, `Type=wayland`, `Remote=false`, the approved local seat, `Active=true`, `State=active`, and that the seat's active-session object path is exactly this session. Require exactly one eligible session; ambiguity means no helper.
3. Verify the session's `Scope` is active and its leader PID remains in that scope. Check the trusted login service and expected leader identity for the supported desktop. `XDG_SESSION_TYPE` alone is not sufficient: the local PAM manual documents that this value may come from the PAM environment.
4. Treat the logind session ID as opaque. Bind state to the boot ID, session ID/object path, scope, UID, and a fresh helper-incarnation nonce. Do not construct unit names, paths, or commands directly from unchecked external input.
5. Have the root supervisor alone create the fixed per-session unit with `BindsTo=session-<validated-id>.scope` and `After=session-<validated-id>.scope`. It must not expose generic `StartTransientUnit`, arbitrary unit properties, or systemd/polkit control to FastAPI.
6. Separately monitor session `Active`/`State`, the seat's active session, lock state, `SessionRemoved`, and logind/systemd connectivity. Inactivation, lock, removal, ambiguity, lost monitoring, or a scope mismatch cancels the helper. `BindsTo=` handles scope disappearance; it does not by itself handle a session that becomes inactive while its scope remains alive.

This is a credible documented **session identity and teardown mechanism**, but it does not solve endpoint discovery. The logind object has no Wayland socket property. On this host the session's PAM-launched processes contain the session ID but not the socket name, while the user manager's display environment is shared and not session-authenticated. GNOME Shell owns the socket from a user-manager cgroup rather than the specific session scope. A GNOME-specific adapter could attempt to validate the active session against the compositor process and its listening socket, but that relationship is not established by the documented logind API and remains unproven here. Do not substitute `systemctl --user show-environment` or a FastAPI-provided `WAYLAND_DISPLAY`.

## 5. Graphical UI isolation comparison

| Option | Required access and behavior | Assessment |
|---|---|---|
| Direct Wayland client | Requires the validated compositor socket and display name. Basic Wayland transport does not require the session D-Bus. A toolkit may need additional runtime files or settings services. A private mount namespace could attempt to expose only the socket and a helper-specific runtime path, but binding a live socket this way has not been tested. | Best candidate for a small native prompt **only after** the endpoint is authenticated and FastAPI has a different UID. With the current UID arrangement, FastAPI has the same DAC identity and can access the same user runtime/socket; a direct Wayland dialog is not a trust boundary against it. |
| XDG Desktop Portal | Requires the session D-Bus connection and portal/backend services. The FileChooser API selects files and mediates file access; it does not render arbitrary change/command confirmation content. The bus is a broad session API, and passing the entire session bus to the helper is not least authority. | Not a solution for the required approval UI. Do not repurpose FileChooser or create a generic D-Bus proxy. A new desktop portal interface would be a separate desktop integration project, not a small configuration setting. |
| Dedicated session UI bridge | A root-owned, session-aware launcher starts a fixed helper process, validates the operation, and exposes only the narrow helper IPC to a separately identified FastAPI service. The helper connects to a verified Wayland endpoint; no browser JS or app-supplied display/environment values reach it. | Best architectural direction if the GNOME-specific endpoint can be safely tied to one logind session. Unix peer credentials must distinguish a dedicated app UID from helper UID; same-UID credentials are insufficient. App identity separation and exact socket handoff are prerequisites, not completed facts. |

Wayland is preferable to X11, but a Wayland socket is still a powerful UI capability: it lets a client create surfaces and participate in the session. The helper must render the validated payload itself. The compositor does not turn a client window into a protected operating-system security prompt. A compromised FastAPI process with the same UID can use the same display path and can submit misleading requests; helper-side UI does not cure that identity collision.

## 6. Proposed credential and capability transition

This is a required target state, **not an implementation recipe validated on this host**:

1. A fixed root-owned system unit is started only by the root session supervisor. Unit files, launcher, helper binary, and any endpoint metadata are not writable by FastAPI or the interactive user. There is no shell, arbitrary executable, socket activation, model-controlled argument, or inherited application descriptor.
2. The credential-drop stage targets the interactive UID `1000` and primary GID `1000`. Its supplementary-group list is explicitly empty unless a narrowly justified non-Docker group is separately approved. It must not inherit `docker` GID `983` or `sudo` GID `27`.
3. For the transition, the launcher needs `CAP_SETGID` to clear groups/set the primary GID and `CAP_SETUID` to change UID. If it itself drops capability-bounding-set entries with `PR_CAPBSET_DROP`, it needs transient `CAP_SETPCAP`. No other capability is justified by this UI-only role. Exact ordering and systemd/`setpriv` interactions are untested.
4. Before final `exec`, drop effective, permitted, inheritable, and ambient capabilities to empty; reduce the bounding set to empty if the selected launch mechanism can do so without retaining a helper capability. Set `NoNewPrivileges=1` before the final helper exec. Verify `/proc/<pid>/status` after exec; do not infer the result from unit directives.
5. Close all inherited file descriptors except any individually reviewed helper IPC/session descriptor. There must be no rootful or rootless Docker socket FD, session-bus FD, project FD, or application listener. Do not pass the full environment; provide only validated session identity and minimum UI variables.
6. Keep the helper in a non-delegated systemd cgroup with `ProtectControlGroups=yes` and no capability to move itself or descendants. It should not spawn shells or arbitrary children. If a toolkit child is unavoidable, verify that it has the same UID/GID/groups, empty capabilities, `NoNewPrivs=1`, and remains in the helper cgroup.

The helper's eventual project-access function may need narrow project file descriptors or a separately validated grant. That does not justify broad access to `/run/user/1000`, session D-Bus, Docker sockets, or execution-broker storage.

## 7. Launch, confirmation, and teardown lifecycle

```text
logind/PAM        root session supervisor       systemd        helper UI        FastAPI        exec broker
    |                       |                      |               |               |                |
    |-- SessionNew(id) ---->|                      |               |               |                |
    |                       |-- query/validate ----|               |               |                |
    |                       |  UID/type/seat/state/scope            |               |                |
    |                       |-- start fixed unit, BindsTo scope --->|               |                |
    |                       |                      |-- set groups/UID/caps/NNP --->|                |
    |                       |                      |               |               |                |
    |                       |                      |               |<-- immutable proposal request --|
    |                       |                      |               | validate payload and session   |
    |                       |                      |               | show actual diff/command        |
    |                       |                      |               |-- apply file change OR           |
    |                       |                      |               |-- issue session-bound ticket --->|
    |                       |                      |               |               |                |
    |-- inactive/locked/removed/property change -->|               |               |                |
    |                       |-- invalidate epoch; cancel pending -->|               |                |
    |                       |-- stop per-session unit ------------>|               |                |
    |                       |                      |-- TERM then cgroup KILL ------>|                |
    |                       |                      |               |               |                |
    |                       |                      |               |   broker checks current session,|
    |                       |                      |               |   incarnation, expiry and nonce |
    |                       |                      |               |               |                |
```

The endpoint handoff is intentionally marked as unresolved: the sequence must not be implemented by copying values from FastAPI or blindly importing the user manager environment.

### Teardown, restart, and ticket rules

- On session inactivity, lock, removal, seat change, logind disconnect, or scope loss: immediately stop accepting proposals; invalidate the session incarnation; cancel prompts; close the UI; stop the unit's entire cgroup. If supervision state is uncertain, fail closed.
- `KillMode=control-group` plus a bounded stop timeout and final kill is the documented process-cleanup mechanism. It is not instantaneous, so operations in progress need cancellation/recovery semantics. No child may escape through cgroup delegation.
- Do not restore pending prompts, write operations, or approvals after a helper/supervisor restart. A restarted helper gets a fresh incarnation nonce; old requests are rejected.
- A signature and short expiry alone cannot revoke a ticket already copied to FastAPI. If logout must invalidate every unconsumed command approval immediately, the broker must perform an online check against the current logind session and helper incarnation (or an equivalent revocation/consume service), and atomically consume a one-time nonce. On uncertainty or supervisor unavailability, reject. An offline signed ticket remains potentially usable until expiry and does not meet the strict logout requirement.
- The broker must also independently enforce its executable/image/resource policy. Session approval cannot expand those broker-owned limits.
- A write or command already committed when logout races its cancellation cannot be retroactively undone. The helper/broker must journal intent and outcome independently, stop in-flight work where possible, and report uncertain completion without replay.

## 8. Threat model and remaining attack surfaces

| Threat | Required boundary / current finding |
|---|---|
| Compromised FastAPI | Must not control logind selection, unit start parameters, environment, executable, Wayland endpoint, helper key, or helper restart. Current FastAPI is UID 1000, same as the helper would be; it can access the same user-owned runtime paths. Move it to a dedicated service UID before claiming process-level separation. |
| Compromised browser JavaScript | Browser approval is only preliminary. JS must have no direct helper IPC or privileged session access. The helper renders its own validated payload and independently confirms it. |
| Same-UID IPC | `SO_PEERCRED` proves UID, not executable identity. With both peers UID 1000, it cannot authenticate FastAPI as a distinct authority. Do not treat a mode-`0600` socket or UID check as separation. |
| Docker/sudo supplementary groups | Root-owned transition must clear them; verify the final helper and children. The helper must have no socket path/FD. This assessment did not connect to either daemon. |
| Session replacement or logout | Bind to exact logind scope and observe active-session state; cancel on inactive/locked/replaced session. The user's manager and runtime directory may span concurrent sessions, so binding only to `user@1000.service` is insufficient. |
| Fake/stale display environment | Do not accept it from FastAPI or the shared user-manager environment. Current logind/session properties do not provide the socket name; the GNOME compositor/session association needs a reviewed, desktop-specific validator. |
| Helper compromise | The helper runs as the interactive user and retains that user's file authority. This architecture does not protect the user or host from helper compromise. |
| Rootful Docker remains active | Keep its daemon and membership unchanged for user workflows, but ensure app/helper/broker identities and FDs cannot access it. The application account's current Docker membership is a separate host risk; this task did not change it. |

## 9. Concrete failure conditions

Do not launch or accept a confirmation if any of these occur:

- logind cannot be reached, its properties are inconsistent, the active session is ambiguous, or the seat's active session does not match the candidate session object;
- session ID, scope, leader, user, class, type, remote status, or active state changes during launch/confirmation;
- the helper relies on the shared user-manager environment or any app-supplied session/display value;
- the Wayland listener cannot be tied to the validated active graphical session, or exposing it requires the entire runtime directory, session-bus credentials, X11 fallback, or a broad D-Bus proxy;
- FastAPI and helper remain the same UID, or app-to-helper authorization relies only on UID credentials;
- the helper/child has Docker or sudo GID, unexpected capabilities, `NoNewPrivs=0`, privileged inherited FDs, or access to either Docker socket;
- descendants leave the controlled cgroup, or session loss does not close the prompt and cancel pending work;
- a broker accepts an unconsumed ticket without checking current session/incarnation, or replay/restart can revive a previous approval;
- failure or ambiguity is converted into a permissive fallback.

## 10. Minimum privileged changes for any future PoC

No changes below were made or authorized. A PoC that actually tests the trust boundary would require separate explicit approval for:

1. A dedicated, non-Docker FastAPI service identity and service configuration, so the app is not UID 1000 and cannot access the user's display/runtime directory. This is necessary before claiming independence from a compromised FastAPI process.
2. A root-owned session supervisor that subscribes to logind on the system bus, validates the exact session, and alone controls a fixed per-session systemd unit. No app polkit grant or general systemd-control API.
3. A root-owned launcher/helper path and system unit with explicit group/capability transition, `NoNewPrivileges`, no inherited FDs, restricted mount view, non-delegated cgroup, and exact `BindsTo`/`After` scope dependency.
4. A reviewed GNOME-specific endpoint-discovery/handoff method that validates the live Wayland socket against the active session. If that requires PAM or desktop-session changes, those exact changes must be designed and approved first; do not edit PAM by default.
5. A harmless test dialog only, plus a procedure for login, inactive-session switch, lock, logout, helper restart, supervisor restart, and descendant cleanup. No project files, writes, command execution, signing keys, Docker, or broker.
6. If command-ticket logout revocation is part of the proof, a broker-side session/incarnation check and one-time consume/revocation state. A UI-only test cannot prove that requirement.

## 11. Is a bounded PoC justified?

**No—not yet for the proposed trust boundary.** A simple dialog PoC would demonstrate only that one process can draw a window. The root-owned logind trigger and systemd scope dependency are documented candidates, but the current GNOME environment has no authenticated `WAYLAND_DISPLAY` handoff from the exact session, and the app/helper same-UID collision would make an adversarial test meaningless.

Next, design the GNOME-specific endpoint association and move FastAPI behind a dedicated UID. If that design can demonstrate a root-validated socket for the exact active logind session, a private view exposing only that endpoint, and broker-side ticket invalidation, then request separate approval for a harmless temporary PoC. If those requirements cannot be met without trusting app-controlled environment, granting broad session access, or relying on same-UID IPC, abandon this same-UID helper launch architecture and redesign the approval boundary.

## 12. Final verification

- The Git branch and HEAD match the initial capture; no commits, staged changes, or history were altered. The only new worktree addition is this requested report; the previous untracked assessment was present before work began.
- No application source, project data, or SQLite database was read or modified for this investigation. Only Git metadata, existing audit assessments, local system/session metadata, and system manuals were inspected.
- No application or system configuration was changed. No user/group, PAM, logind, systemd, portal, or Docker configuration was modified.
- No service was started or stopped. No helper or UI test was launched. No Docker daemon or Docker socket was contacted.
- No project tests were run. The report is assessment-only; implementation and the privileged PoC remain blocked.

## References

### Repository assessments

- [20261221-1948-phase-4-desktop-helper-isolation-feasibility.md](./20261221-1948-phase-4-desktop-helper-isolation-feasibility.md)
- [phase-4-desktop-helper-credential-isolation.md](./phase-4-desktop-helper-credential-isolation.md)
- [phase-4-project-access-and-service-migration.md](./phase-4-project-access-and-service-migration.md)
- [phase-4-independent-approval-authority.md](./phase-4-independent-approval-authority.md)

### Local manuals and upstream documentation

- Local `pam_systemd(8)`, `systemd.unit(5)`, `systemd.kill(5)`, and `systemd.exec(5)` manuals for systemd 255.
- [org.freedesktop.login1 D-Bus API](https://www.freedesktop.org/software/systemd/man/latest/org.freedesktop.login1.html)
- [pam_systemd(8)](https://www.freedesktop.org/software/systemd/man/latest/pam_systemd.html)
- [systemd.unit(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.unit.html)
- [systemd.kill(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.kill.html)
- [systemd.exec(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
- [XDG Desktop Portal FileChooser](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html)
