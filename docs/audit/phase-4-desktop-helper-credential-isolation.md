# Phase 4: Desktop Helper Credential Isolation

**Status:** Assessment only; no helper launch mechanism has passed a live feasibility gate  
**Assessment date:** 2026-12-21  
**Conclusion:** **NO-GO for helper implementation or service activation.** A root-managed credential-drop launcher is a plausible candidate, but native-session compatibility and lifecycle are unverified. Keep Phase 4 blocked.

## 1. Executive recommendation

The normal user-session launch is unsafe for the required boundary. The interactive account is in the `docker` group (GID 983); processes started normally from that login, including user-systemd services, inherit that group and can access the rootful socket at `/var/run/docker.sock` (`root:docker`, mode `0660`).

Systemd's ordinary `SupplementaryGroups=` setting is not a solution: it adds to the groups from the user's account database; it does not remove them. A system service with `User=<interactive-user>` also initializes supplementary groups from the account database. A user service cannot switch to another UID, and the active user manager has no `CAP_SETGID` with which to clear its inherited groups.

There is a **candidate, not a proven design**: a root-owned system service could run a fixed, minimal credential-drop stage (the installed `/usr/bin/setpriv`) that clears supplementary groups, sets the interactive UID and primary GID, drops capabilities, sets `NoNewPrivileges`, and only then `exec`s a root-owned helper binary. The helper would run as the interactive UID, with no Docker GID, no Docker socket descriptor, and no rootless Docker access. It could potentially use the user's Wayland and session bus endpoints because they belong to the same UID.

That candidate has not been tested and the system service does not automatically inherit the graphical session's environment. There is no helper, unit, or approved environment handoff in the current repository or inspected system state. The helper must also stop with the graphical session and must not expose the whole runtime directory or session credentials. **Do not implement or install this candidate yet.** A separate, explicitly authorized proof-of-feasibility is required. If it cannot pass every credential, UI, and lifecycle check below, redesign the desktop bridge rather than accepting Docker-group access.

## 2. Evidence: verified facts and unverified assumptions

### Verified during this read-only assessment

- Current account: UID/GID `1000:1000`; supplementary groups include `docker` GID `983` and `sudo` GID `27`.
- `/var/run/docker.sock` is a Unix socket owned by `root:docker`, mode `srw-rw----` (`0660`). No connection or Docker request was made.
- Active user systemd manager (PID 3996) has the same supplementary group list, including GID 983. Its effective capabilities do not include `CAP_SETGID`; it has no file descriptor pointing to `docker.sock`.
- systemd is `255.4-1ubuntu8.19`. The local `systemd.exec(5)` documentation says `User=` initializes supplementary groups from the account database and `SupplementaryGroups=` extends that list. It also says `User=`, `Group=`, and related identity settings are not supported for ordinary per-user services, which may only run as their manager's user.
- `setpriv` is already available at `/usr/bin/setpriv`, util-linux `2.39.3`; its documented `--clear-groups` option clears supplementary groups. `setgroups(2)` requires `CAP_SETGID`.
- Current graphical session is active and Wayland-based. The current shell and user-manager environment contain `XDG_RUNTIME_DIR`, `WAYLAND_DISPLAY`, `DISPLAY`, `DBUS_SESSION_BUS_ADDRESS`, and `XAUTHORITY`. `/run/user/1000` is mode `0700`; the Wayland socket and session bus exist. The Xauthority file is mode `0600`.
- User linger is off. No Puter helper process or matching system service was found. `/run/user/1000/docker.sock` is absent; the rootless execution service/socket is not configured at this path.
- The repository's folder picker is currently launched by FastAPI using fixed Zenity arguments; no helper implementation exists. The app binds Uvicorn to `127.0.0.1`.

### Not verified

- No process has been launched with the proposed restricted credentials. Therefore no helper UID/GID, supplementary group list, capabilities, `NoNewPrivs`, environment, inherited FDs, filesystem permissions, or child-process credentials have been measured.
- A system-managed process has not been shown to display a native Wayland dialog or call the user's portal/session services.
- No logout/login, restart, or active-session binding behavior has been tested.
- No rootful socket connection was attempted. The rootless Docker daemon is not configured, so its future private socket cannot be tested here.
- A file permission check on a socket pathname can establish whether the helper's credentials satisfy the socket mode/ACL. A real `connect()` test would contact the prohibited rootful daemon and was not performed. Future checks must not connect.

## 3. Launch mechanism comparison

| Mechanism | Docker-group result | Desktop/session result | Decision |
|---|---|---|---|
| Ordinary per-user systemd service | Inherits the user manager's groups, including Docker GID 983. The user manager lacks `CAP_SETGID`; `setpriv --clear-groups` cannot remove groups from this unprivileged context. `SupplementaryGroups=` is not a removal mechanism. | Inherits session environment, but this does not repair the credential failure. | **Reject.** |
| System service with `User=<interactive-user>` and `SupplementaryGroups=` | `User=` initializes the user's default supplementary groups; `SupplementaryGroups=` adds more. Docker remains. | The service manager does not automatically inherit the per-user manager's dynamic Wayland/display variables. | **Reject as configured.** |
| System service with root-managed fixed credential-drop stage | A root-owned, fixed launcher can clear supplementary groups before it executes the helper. The helper itself can then run with UID 1000, primary GID 1000, no Docker GID, and no capabilities. `setpriv` is present, but this launch has not been exercised. | Same-UID filesystem permissions make selected session endpoints reachable, but env handoff, portal calls, UI display, runtime-directory confinement, and logout binding remain unproven. | **Candidate for a separately authorized feasibility test; not yet approved or proven.** |
| User-session bridge plus separate helper | A bridge launched normally from the desktop also has Docker GID 983. Calling it “UI-only” does not remove its OS permission to access the rootful socket. | It can see the graphical session, but it expands the trusted surface and can receive app-triggered prompts. A different-UID portal bridge would need a narrowly scoped, verified session IPC grant. | **Reject unless redesigned so the bridge itself has no Docker GID and no Docker socket access.** |

### Candidate process boundary

If a later feasibility test is authorized, evaluate a **system-manager-controlled, root-owned unit** with a fixed credential-drop step:

1. PID 1 starts only a fixed system binary and root-owned unit configuration. No model/app-supplied executable, argument, group list, path, environment, or unit name is accepted.
2. The credential-drop step clears all supplementary groups, sets the interactive UID and primary GID, sets `NoNewPrivileges`, clears capability sets, and immediately `exec`s the helper. Add only individually reviewed non-Docker groups if a project demonstrably requires one; never include `docker` or `sudo`.
3. The helper binary and launch configuration are not writable by the app or the interactive user's project tree. The helper process must show the expected UID/GID, no Docker GID, no effective/permitted/ambient capabilities, `NoNewPrivs=1`, and no privileged parent after the transition.
4. No socket activation or inherited application FDs are configured. The helper gets no rootful or rootless Docker socket descriptor, path, `DOCKER_HOST`, or Docker CLI context.
5. The helper is started only for the active graphical session and is stopped when that session ends. Linger remains disabled. On logout/restart, pending prompts are cancelled, project handles are revalidated, and no approval or command is replayed.

This is a root-managed credential transition, not a root-running helper. It nevertheless requires an administrator-controlled launch configuration and careful audit of the short pre-exec privileged stage. Do not configure `User=<interactive-user>` on this unit and assume `SupplementaryGroups=` removes Docker; the documented behavior is the opposite.

## 4. Graphical-session integration

### Current session facts

The current session is Wayland, with a Wayland display socket, XWayland `DISPLAY`, a user D-Bus session socket, and a user-manager environment containing the display variables. The runtime directory is private to UID 1000 (`0700`); the session bus socket's filesystem mode is permissive, but D-Bus authentication and policy still apply. The Xauthority file is user-only (`0600`).

### Requirements for the candidate

- Prefer Wayland-native dialogs and the documented XDG FileChooser portal. Do not use X11 or pass `XAUTHORITY` unless required and separately justified; X11 is not an acceptable fallback that weakens the process boundary.
- A system service does **not** automatically receive the user manager's session environment. Any handoff must be per-session, allowlisted, and unavailable to FastAPI. Do not accept `DISPLAY`, `WAYLAND_DISPLAY`, bus addresses, `XAUTHORITY`, group lists, or arbitrary environment values from app IPC.
- The helper runs under the same UID as the interactive user; it can consequently access that user's runtime directory and files unless further confined. Do not broadly bind-mount or grant the entire `/run/user/1000` directory to a different identity. Evaluate a mount namespace exposing only the needed Wayland endpoint and narrowly required session-bus/portal connection.
- The user bus is a broad session API, not just a dialog socket. Restrict helper code to the required portal/UI calls; do not expose a generic D-Bus proxy to FastAPI.
- The FileChooser portal can present native selection UI and return selected file access, but its use by this proposed system-managed process and its grant lifecycle have not been tested. It does not by itself provide the helper's file-change/command-confirmation policy.
- On Wayland session termination, helper dialogs must close and the process must exit. A later login must establish a fresh environment/session binding. Do not enable linger or keep a stale helper waiting for a future display.

The present environment makes same-UID Wayland access plausible, but it does not prove that the system-managed, group-restricted service can be started and stopped reliably with the right session environment. That is the central unverified condition.

## 5. Credential and socket-isolation verification procedure

Perform these checks only in a separately authorized, harmless feasibility test. Do not contact either Docker daemon.

### Process credentials

For the actual helper PID and every child used to render a dialog, record:

- `/proc/<pid>/status`: all four UID/GID values, supplementary `Groups`, `CapInh`, `CapPrm`, `CapEff`, `CapBnd`, `CapAmb`, and `NoNewPrivs`;
- the process's executable, parent process, unit, and command line;
- `/proc/<pid>/fd` symlink targets, confirming no descriptor refers to `/var/run/docker.sock`, any Docker context socket, or the execution account's rootless socket;
- the helper's allowlisted environment and arguments, confirming no Docker endpoint/context or app-controlled session variables.

Required: real/effective/saved/filesystem UID are the interactive UID; primary GID is the expected primary group; supplementary groups are an explicit non-Docker allowlist; Docker GID 983 and sudo GID 27 are absent; all capabilities are empty; `NoNewPrivs=1`; no privileged helper parent remains. Child/dialog processes must inherit the same safe credential state.

### Socket access without connecting

- Re-read socket owner, group, mode, and ACL. Check the helper's effective group list against those permissions.
- Under the helper's actual credentials, use a pathname permission check (`faccessat`/equivalent) and confirm access to `/var/run/docker.sock` is denied. Do not call `connect()`, `docker`, `curl` against a socket, or any Docker API.
- Confirm no inherited socket FD and no socket path/host variable in environment, arguments, or IPC payloads.
- Confirm the rootless socket is absent or inaccessible to the helper by its path permissions and group/UID configuration, and that no FD is inherited. Never probe the rootless daemon by connecting.
- The filesystem permission check is not a functional daemon protocol test. Record that limitation; the no-connect restriction takes precedence.

### Session/UI lifecycle

- With a harmless fixed test dialog only, prove the helper displays on the active Wayland session using only the allowed session endpoints.
- Verify the helper starts only after a graphical session is active, exits on logout, and does not survive via linger. Test a new login and helper restart with different session environment values.
- Confirm a FastAPI request cannot alter the launch environment, choose a display endpoint, start arbitrary units, or supply executable arguments. It may request a proposal review only through the restricted helper protocol.
- On helper restart or session loss, discard pending confirmations, do not issue late tickets, and require a new explicit review. Check no stale dialogs or child processes remain.

## 6. Failure conditions that disable the helper

Treat any of the following as a hard failure; do not expose project-write or command-approval APIs:

- Docker GID 983 or sudo GID 27 appears in the helper or child supplementary group list.
- `CAP_SETGID`, any other effective/permitted/ambient capability, `NoNewPrivs=0`, UID 0, or a privileged helper child remains.
- A file/permission check grants access to `/var/run/docker.sock`; a Docker socket FD is inherited; or a Docker endpoint appears in environment, arguments, or IPC.
- The private rootless socket is accessible or inherited.
- The systemd unit uses ordinary `User=` plus `SupplementaryGroups=` as if it removed account groups.
- The native UI works only after granting another account broad access to the user's runtime directory/session credentials, or by running the helper with the Docker GID.
- Session environment is passed from FastAPI or an untrusted request, stale session values remain after logout, or the helper can remain alive without the graphical session.
- Group dropping depends on a user-controlled wrapper, writable unit file, mutable executable path, shell command, or arbitrary launch arguments.
- Restart may auto-confirm, auto-apply, or replay a command ticket.
- Any required condition cannot be observed using credentials and metadata without contacting the rootful daemon. Do not relax the no-connect restriction to obtain a pass.

## 7. Security and lifecycle risks

- A helper launched with the interactive UID retains ordinary user-level access to that user's files. Dropping supplemental groups does not sandbox its home access. This remains an explicit trust assumption.
- A root-managed `setpriv` launch has a privileged pre-exec stage. The unit and executable must be fixed and administrator-owned; FastAPI must have no systemd control path or influence over the launch command/environment.
- `NoNewPrivileges`, empty capability sets, and an explicit group list are required so the helper and its children cannot regain the Docker GID or use setuid/setgid elevation. `setgroups()` requires `CAP_SETGID`; the unprivileged helper must not retain it.
- If project files rely on supplementary groups, clearing all groups may make them inaccessible. Add only specifically reviewed non-Docker groups or fail closed; never restore the full login group list.
- A session bridge with the Docker GID still has rootful-daemon access even if its API is nominally UI-only. A distinct-UID portal bridge may reduce that access but needs a reviewed, narrow grant; no such integration is established by current evidence.
- The existing interactive account itself remains in the Docker group and retains root-equivalent authority through its own processes. This design cannot protect the host from compromise of that account.
- The user manager has the complete login group list. A compromised FastAPI process must not be able to ask it to launch arbitrary units, change its environment, or invoke a helper wrapper with attacker-controlled parameters.

## 8. Go/no-go and next gate

### Decision: NO-GO now

The standard systemd-user and `User=interactive` service approaches are disproven for the required group boundary. A fixed root-managed `setpriv` transition is technically plausible and the binary is present, but the complete requirement—group-stripped process plus native Wayland UI plus secure environment handoff plus logout/restart containment—has not been demonstrated.

Therefore:

- do not create or start the helper service;
- do not implement approval or project IPC;
- do not change group membership or any system configuration;
- do not proceed to Phase 4 execution implementation.

The only next step that could change this verdict is a separately authorized feasibility test of the fixed root-managed drop-before-exec candidate, using a harmless UI-only test and no Docker connections. If the test cannot pass all checks in sections 5–6, stop and redesign the desktop bridge, likely around a separate helper identity and a narrowly mediated desktop portal rather than same-UID direct session access.

Passing this launch feasibility test would clear **only** the helper credential/UI gate. It would not clear service-account approval, project-grant design, SQLite migration, rootless Docker verification, quota-backed storage, or resource enforcement.

## References

### Repository evidence

- [`app/main.py`](../../app/main.py): `POST /api/project/pick` launches Zenity with fixed arguments; the chooser starts at `Path.home()`.
- [`app/__main__.py`](../../app/__main__.py): local Uvicorn startup.
- [`phase-4-project-access-and-service-migration.md`](./phase-4-project-access-and-service-migration.md): proposed selected-project helper boundary.
- [`phase-4-independent-approval-authority.md`](./phase-4-independent-approval-authority.md): native approval and ticket design; this report adds the credential feasibility gate.

### Local machine observations

Read-only observations on 2026-12-21: UID/GID and groups from `id` and `/proc`; rootful socket metadata from `stat`; systemd manager credentials from `/proc/3996/status`; session values from selected environment variables and `systemctl --user show-environment`; graphical endpoint metadata from `stat`; helper process/unit absence from process and unit listings. No Docker socket was opened or connected.

### External documentation

- [systemd.exec(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html) — `User=` and `SupplementaryGroups=` behavior.
- [setpriv(1)](https://man7.org/linux/man-pages/man1/setpriv.1.html) — credential-changing wrapper and `--clear-groups`.
- [setgroups(2)](https://man7.org/linux/man-pages/man2/setgroups.2.html) — `CAP_SETGID` requirement.
- [XDG Desktop Portal FileChooser](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html) — user-mediated file selection and document access.
