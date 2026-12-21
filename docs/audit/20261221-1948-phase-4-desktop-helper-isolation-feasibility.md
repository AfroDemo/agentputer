# Phase 4: Desktop Helper Isolation Feasibility

**Assessment time:** 2026-12-21 19:48 +03:00
**Scope:** Read-only feasibility assessment; no helper, service, or credential transition was launched.
**Executive verdict:** **NO-GO** for helper implementation, service activation, or enabling Phase 4 execution.

## 1. Executive verdict

A root-managed `setpriv` stage is a plausible way to remove the interactive user's supplementary groups before executing a helper as that user. The installed `setpriv` supports the required operations, and the active Wayland session and GNOME portals exist.

That is not enough to approve this launch architecture. No helper process has demonstrated the required UID, groups, capabilities, `NoNewPrivs`, socket denial, graphical dialog, child-process state, or logout behavior. More importantly, the FastAPI process currently runs as the same UID as the proposed helper and inherits both Docker GID 983 and sudo GID 27. The user-manager environment and D-Bus session therefore cannot yet be treated as an independent, application-uncontrolled handoff. No trusted session-registration mechanism or session-bound helper unit exists.

**Keep Phase 4 at NO-GO.** A narrowly scoped temporary proof-of-concept is justified only as a separately authorized experiment. It must prove real session discovery and teardown, not merely display a dialog after receiving manually supplied environment values. No required criterion is deemed satisfied by this report.

## 2. Verified current environment

Read-only observations on this host:

| Area | Observation |
|---|---|
| Repository | Branch `main`, HEAD `b1c4addcbe2310051eecb4122c24fe1260f9e33b`; working tree was clean before this report; no staged changes. |
| Interactive account | UID/GID `1000:1000`; groups include `docker` 983, `sudo` 27, and `ollama` 984. |
| FastAPI process | PID 693460, `python -m app`, UID/GID `1000:1000`, supplementary groups include Docker 983 and sudo 27. `CapEff` is empty and `NoNewPrivs=0`. No Docker socket FD was found in its descriptor links. |
| Rootful Docker | `dockerd` is running as UID 0 (PID 2858). `/var/run/docker.sock` is `root:docker`, mode `0660`, ACL `user::rw-, group::rw-, other::---`. The current account's mode/ACL permission check reports writable because it is in group 983. **No connection or request was made to this socket.** |
| Rootless Docker | `/run/user/1000/docker.sock` is absent. No `puter-lab` service unit or helper process was found. No claim is made about a future broker socket or alternate path. |
| Session | systemd 255.4-1ubuntu8.19; active login session 2, `Type=wayland`, `Scope=session-2.scope`, `Leader=3982`, `Seat=seat0`; linger is off. |
| User systemd manager | PID 3996 has UID/GID `1000:1000`, the full login supplementary group list including Docker and sudo, and `NoNewPrivs=0`. Its effective/permitted capability value is `0x0000000800000000` (`CAP_WAKE_ALARM`), not `CAP_SETGID` or `CAP_SETUID`. No Docker/containerd descriptor was found. |
| Wayland/Xwayland | `XDG_RUNTIME_DIR=/run/user/1000`, `WAYLAND_DISPLAY=wayland-0`, `DISPLAY=:0`, `XDG_SESSION_TYPE=wayland`, `XDG_CURRENT_DESKTOP=ubuntu:GNOME`. Runtime directory is `1000:1000`, mode `0700`. Wayland socket is `1000:1000`, mode `0775` (other users lack write permission). Xauthority is mode `0600`, owned by UID 1000. |
| User D-Bus | `DBUS_SESSION_BUS_ADDRESS=unix:path=/run/user/1000/bus`; bus socket is `1000:1000`, mode `0666`, under the mode-`0700` runtime directory. The active user-manager environment contains the observed display and bus variables. |
| Portals | `xdg-desktop-portal` 1.18.4, GNOME backend 46.2, GTK backend 1.15.1 are installed; the portal, GNOME, and GTK user services are active. Installed portal descriptors include GNOME and GTK backends. This verifies availability, not helper compatibility or dialog behavior. |
| `setpriv` | `/usr/bin/setpriv`, util-linux 2.39.3, owned `root:root`, mode `0755`; no file capabilities were reported by `getcap`. It is not setuid. Its help lists `--clear-groups`, `--regid`, `--reuid`, capability-set options, and `--no-new-privs`. |

The user manager's `CapEff` does not include `CAP_SETGID`; its `setpriv --dump` state retains the login groups. The running FastAPI process has the same UID and supplementary groups as the user manager. These are current-state facts, not a test of the proposed helper.

## 3. `setpriv` and launch-stage privilege requirements

Local `setpriv(1)` and `setgroups(2)` documentation establishes:

- `--clear-groups` invokes the supplementary-group operation. `setgroups(2)` requires `CAP_SETGID` in the caller's user namespace. Changing the primary GID also requires `CAP_SETGID`; switching to UID 1000 requires `CAP_SETUID` unless the target matches an already permitted UID.
- A normal user-session process here lacks `CAP_SETGID`, so it cannot clear GID 983 itself. `setpriv` is a non-setuid wrapper and has no file capability to provide that authority.
- `--reuid`/`--regid` do **not** by themselves clear capability sets. The local manual explicitly warns that changing UID/GID does not change capabilities. The final helper must be measured after `exec`, not assumed clean.
- `--inh-caps`, `--ambient-caps`, and `--bounding-set` are available. Dropping entries from the bounding set requires `CAP_SETPCAP` (`PR_CAPBSET_DROP`); the launch stage must retain it transiently if `setpriv` performs that operation. The exact capability set/order and resulting effective/permitted sets have not been tested.
- `--no-new-privs` prevents `execve()` from granting new privileges through set-user-ID/set-group-ID bits or file capabilities. The bit is inherited by children and cannot be unset. It does not remove privileges already held by the process.
- Local `systemd.exec(5)` documents that `User=` initializes supplementary groups from the user/group database and `SupplementaryGroups=` **extends** that list. Therefore a system service with `User=1000` plus `SupplementaryGroups=` is not a group-removal mechanism. The identity directives are for system services, not ordinary services in a user manager.

This supports a candidate transition: a fixed root-managed service starts the root-owned `setpriv` binary with enough authority to set GID/groups and UID, then `exec`s a fixed root-owned helper. The unit and helper must not be writable by FastAPI or the interactive user. `NoNewPrivileges` and capability restrictions must be enforced and inspected on the resulting helper and every child. This is a design hypothesis—not a demonstrated command line or a passing process boundary.

## 4. Graphical-session integration findings

### Wayland

The current Wayland socket is owned by UID/GID 1000 and exists inside `/run/user/1000`. A helper with UID 1000 can reach it, but the runtime directory is not a per-process boundary: another process with the same UID, including the current FastAPI process, shares that identity and can access the directory. Dropping Docker and sudo groups does not restrict the helper's ordinary access to the user's files or runtime objects.

A system service does not automatically receive the active desktop's dynamic environment. The active user manager currently has `WAYLAND_DISPLAY`, `XDG_RUNTIME_DIR`, and other session values, but no trusted transfer from that manager to a root-managed helper was found. The environment is not an independent source while FastAPI runs as the same UID; any proposal to trust it must address same-UID control of the user bus/manager rather than treating `systemctl --user show-environment` as an authentication boundary.

Systemd mount-namespace features such as `InaccessiblePaths=` and `BindPaths=` make a narrow view of filesystem paths technically plausible. A future prototype could expose only the required Wayland socket at a helper-specific runtime path, rather than the whole runtime directory. This was not configured or tested, and same-UID access through other paths must also be considered.

### D-Bus and desktop portals

The user bus and portal services are active. The D-Bus socket's permissive mode is not proof that arbitrary bus calls are authorized; D-Bus credentials and service policy remain relevant. Conversely, connecting the helper to the user's session bus is not automatically narrow: it exposes a broad session API, and a same-UID FastAPI process can reach that same session.

The XDG FileChooser portal is suitable for user-mediated file selection. It is not a generic API for rendering arbitrary confirmation content such as an exact multi-file diff or command/resource summary. A custom native confirmation would likely require a small Wayland client (for example GTK) or an additional reviewed UI bridge. Either option is untested with the proposed dropped credentials. No generic D-Bus proxy should be exposed to the application.

### X11

The current `DISPLAY=:0` is Xwayland and its Xauthority file is user-only. X11 is not a safer fallback: it would still rely on session credentials and can grant broader session interaction than a Wayland-native client. No X11 launch was tested; Wayland remains the preferred proof target.

### Session lifecycle and environment handoff

The current graphical login has a concrete logind scope, `session-2.scope`, but no helper unit is bound to it. `Linger=no` is useful but does not prove a helper is tied to this specific graphical session; a user manager can serve more than one session. A static service bound only to `user@1000.service` would not demonstrate termination on logout of one particular graphical session.

A viable design needs a trusted root-managed session adapter that validates the active logind session, supplies only an allowlisted environment, and binds helper lifetime to that exact session scope. No such adapter, PAM/systemd hook, or approved environment handoff exists here. Do not accept session ID, display variables, D-Bus address, executable, arguments, or arbitrary environment values from FastAPI.

## 5. Proposed architecture and security boundaries

If a later experiment is authorized, evaluate—not yet approve—the following:

1. A fixed, root-owned system unit is started by trusted session integration, not by an application-selected unit or transient command.
2. Its fixed `ExecStart` invokes root-owned `setpriv` with an audited transition to UID 1000, primary GID 1000, and an explicit supplementary-group policy that omits GID 983 and GID 27. No shell, project path, executable, group list, or environment comes from an IPC request.
3. The helper is an immutable root-owned executable. It receives only validated data proposals over a narrow local IPC channel; browser/app approval is not treated as helper approval. The helper itself displays the actual validated operation.
4. The service uses a per-session environment handoff, a restricted filesystem view exposing only the chosen UI endpoint(s), no socket activation, and no inherited application file descriptors. D-Bus is omitted unless a specific required portal call is proven; if needed, its broader authority must be addressed.
5. The helper fails closed if session identity, group drop, capability state, `NoNewPrivs`, display connection, socket-denial checks, or service binding cannot be verified. On session end, stop the entire helper cgroup, close dialogs, invalidate pending requests, and never replay an operation.
6. Children may only be created as fixed UI components; verify each child has the same safe UID/groups, empty effective/permitted/ambient capabilities, and `NoNewPrivs=1`. `NoNewPrivileges` does not prevent same-UID access to user files or arbitrary same-UID process actions.

FastAPI must run under a separate service identity before this can be an independent boundary. It currently runs as UID 1000 with the interactive account's Docker and sudo groups. A same-UID local IPC peer cannot be distinguished reliably by UID credentials alone, and the application can access the user's session bus/runtime namespace. Keep app identity migration as a separate gate.

The rootless execution broker must also remain a separate identity. Its future socket must not be placed in a runtime directory accessible to UID 1000, inherited by the helper, or exposed through a broad D-Bus/Unix-socket proxy. The known rootless socket path is absent now, so future broker isolation is unverified.

## 6. Acceptance criteria and evidence

| Security acceptance criterion | Current evidence | Result |
|---|---|---|
| Helper UID is the interactive user and never root | No helper process or unit exists. | **Not demonstrated.** |
| Docker GID 983 and sudo GID 27 absent | `setpriv --clear-groups` exists; kernel docs require `CAP_SETGID`. Current login, user manager, and FastAPI include both groups. | **Mechanism plausible; not demonstrated.** |
| No effective/permitted capability enabling privilege escalation | User manager has `CAP_WAKE_ALARM`; FastAPI has empty `CapEff`/`CapPrm`; no helper exists. `setpriv` UID/GID options alone do not drop capabilities. | **Not demonstrated.** |
| `NoNewPrivileges` enabled | `setpriv --no-new-privs` is supported and inherited by children; current app/user manager have `NoNewPrivs=0`. | **Mechanism available; not demonstrated on helper.** |
| No inherited Docker socket FDs | No helper exists. No Docker FD found in FastAPI or user manager. | **Not demonstrated for helper.** |
| Rootful socket inaccessible | Socket ACL is `root:docker 0660`; current account and FastAPI have GID 983 and the current-user permission check succeeds. | **Not satisfied by current app; helper denial untested.** |
| No access to broker/rootless socket except authorized IPC | Known per-user Docker socket absent; no broker unit found. Same-UID helper would otherwise be able to access objects in the same runtime directory. | **Not demonstrated.** |
| Native UI without broad session access | Wayland and portal services are active; no restricted helper dialog has been shown. Same UID can access the full user runtime directory. | **Not demonstrated.** |
| App cannot select executable/args/environment | Static root-owned unit could enforce fixed values, but no unit or IPC exists. FastAPI currently shares UID 1000 and the user bus. | **Not demonstrated; current identity is inadequate.** |
| Lifecycle tied to authenticated graphical session | Session 2 is active under `session-2.scope`; no helper binding exists and no logout test was run. | **Not demonstrated.** |
| Children cannot regain removed privileges | `NoNewPrivileges` is available and inherited; no helper child exists. Same-UID filesystem authority remains. | **Not demonstrated.** |
| Failure of any prerequisite prevents start | No launcher or fail-closed checks exist. | **Not implemented.** |

## 7. Unresolved questions and hard failure conditions

The following must be resolved and proven before a GO:

- What root-owned mechanism starts the helper for exactly the active Wayland session and stops it when that session ends?
- How is session identity and `WAYLAND_DISPLAY` obtained without trusting a mutable user-manager environment or application input?
- Can a root-managed `setpriv` process, with only transition-required privilege, produce a helper with the required UID/GID/capability/NNP state under this kernel and systemd configuration?
- Can that exact process display and dismiss a native Wayland confirmation after exposing no broad runtime directory or session credentials?
- Does a direct Wayland UI avoid user D-Bus entirely? If not, what least-authority D-Bus/portal access is technically enforceable?
- Can the service bind to the exact logind session scope and kill all descendants on logout, session replacement, helper crash, or systemd restart?
- How will the helper's same-UID access to the user's full filesystem be accepted as part of the trust model, while FastAPI is moved to a separate identity?
- Where will the future rootless broker socket live, and how will the helper be denied access by path and file descriptor?

**Fail closed** if Docker or sudo GID appears in any helper/child group list; any unexpected capability or `NoNewPrivs=0` is observed; socket-path access is allowed; an unexpected Docker FD/path appears; app-controlled values reach the launcher; UI requires broadening runtime/session permissions; or the helper remains after the exact graphical session ends. Do not use a rootful Docker connection to test denial.

## 8. Is a temporary proof-of-concept justified?

**Yes, conditionally, as a separate authorization—not as implementation approval.** The installed `setpriv`, active Wayland session, and active portals justify testing the hypothesis. A UI-only PoC can answer whether one fixed Wayland dialog can run under the dropped credentials and whether child credentials remain restricted.

However, a one-off command launched manually with copied environment variables would prove only the credential/UI combination for that one invocation. It would **not** prove trusted environment handoff, resistance to app influence, session replacement, or logout teardown. The PoC must include a real session-bound launch and lifecycle path. If that path requires broad access to `/run/user/1000`, user-manager control from FastAPI, X11 fallback, Docker GID, or persistent helper operation after logout, stop and redesign.

## 9. Privileged changes required for a separately approved PoC

None of these changes were made in this assessment. A credible PoC would require explicit authorization for, at minimum:

1. A minimal harmless UI-test executable installed at a fixed root-owned path (for example under `/usr/local/libexec`), not writable by the app or interactive user. It must not read projects, write files, execute commands, sign tickets, or contact Docker.
2. A temporary root-owned systemd service or equivalent system-manager launch configuration with a fixed executable/argument/environment allowlist, required UID/GID transition capabilities only, `NoNewPrivileges`, capability restrictions, no socket activation, no Docker endpoints, and cgroup-wide child cleanup.
3. A root-managed, session-aware activation/environment handoff that validates the logind session and binds the service lifetime to its exact `session-N.scope`. This may require a temporary systemd/PAM/session integration; the design and necessity must be approved before installation.
4. A temporary runtime/mount-namespace configuration exposing only the specific Wayland socket and any specifically justified portal/D-Bus endpoint. No ACL or permission changes to `/var/run/docker.sock`, no access to the whole runtime directory, no `docker`/`sudo` group changes, and no rootless daemon configuration.
5. A controlled test procedure and cleanup authorization covering the temporary binary, unit/configuration, runtime path, and generated logs. Start/stop and removal actions require separate approval; they are outside this report.

Do not grant FastAPI polkit authority to start arbitrary units or pass arbitrary transient-unit properties. If the session integration cannot be implemented without such a grant, the candidate fails.

## 10. Recommended next step

Keep Phase 4 **NO-GO**. Before authorizing the PoC, produce a short, fixed launch/session-binding design that names the trusted session trigger, environment source, exact unit dependency, filesystem view, capability transition, and teardown behavior. Then request explicit authorization for only the temporary privileged changes in section 9.

If a PoC is approved and any acceptance row in section 6 fails or cannot be measured without contacting a Docker daemon, stop. A passing PoC would clear only the helper credential/UI gate; project grants, app/service identities, SQLite migration, independent approval protocol, rootless runtime, hard-quota storage, and resource enforcement remain separate blockers.

## Verification and limitations

- Initial Git state: clean working tree, branch `main`, HEAD `b1c4addcbe2310051eecb4122c24fe1260f9e33b`; no staged changes.
- No application, database, user/group, systemd unit, portal, Docker, or system configuration was changed. The only intended repository change is this requested report; no project tests were run.
- No `sudo`, Docker client, Docker socket `connect()`, daemon API, rootless runtime start, project read, project command, or project write was used.
- Socket metadata, ACLs, `/proc` credential fields, `setpriv --dump`, session metadata, package/unit state, and local man-page text were read only. No test helper was launched, so runtime acceptance criteria remain unproven.

## References

### Repository assessments and source

- [`phase-4-desktop-helper-credential-isolation.md`](./phase-4-desktop-helper-credential-isolation.md) — prior read-only launch feasibility assessment.
- [`phase-4-project-access-and-service-migration.md`](./phase-4-project-access-and-service-migration.md) — proposed project-helper boundary and app service identity.
- [`phase-4-independent-approval-authority.md`](./phase-4-independent-approval-authority.md) — helper-owned native approval authority and broker trust boundary.
- [`phase-4-execution-isolation-design.md`](./phase-4-execution-isolation-design.md) — execution broker/rootless Docker and resource-isolation gates.
- [`app/main.py`](../../app/main.py) — current project picker launches Zenity from the FastAPI process.

### Local documentation and external specifications

- Local `setpriv(1)`, `setgroups(2)`, `setuid(2)`, and `systemd.exec(5)` manuals inspected on this host.
- [setpriv(1)](https://man7.org/linux/man-pages/man1/setpriv.1.html)
- [setgroups(2)](https://man7.org/linux/man-pages/man2/setgroups.2.html)
- [setuid(2)](https://man7.org/linux/man-pages/man2/setuid.2.html)
- [systemd.exec(5)](https://www.freedesktop.org/software/systemd/man/latest/systemd.exec.html)
- [XDG Desktop Portal FileChooser](https://flatpak.github.io/xdg-desktop-portal/docs/doc-org.freedesktop.portal.FileChooser.html)
