# Phase 5: Execution Isolation Implementation Plan

**Status:** Planning only; no application code, tests, permissions, or services changed in this pass  
**Plan date:** 2026-12-21  
**Branch:** main  
**HEAD:** 81f99de8b66e6368181895e43947ff9d1d05ea79  
**Location:** docs/audit/17325321Dec2026_phase5-execution-isolation-plan.md

## Read-only decision context (Phase 4 — closed, do not reopen)

1. Execution authority threat model: **Path A** — protect the user from a misbehaving or dangerous agent/model, not from a compromised FastAPI process, compromised browser JavaScript, or malicious software already running as the desktop UID. This is an explicit reduction in scope.
2. Disclosure threat model: **Option D** — bounded, audited, revocable project-read grants. No confidentiality claim of file content from any component authorized to receive it (FastAPI, browser, model provider). Only scope, volume, and duration are limited, with audit and revocation.
3. Accepted gap under Path A: a compromised FastAPI can forge an "approved" signal in the browser round-trip. Execution isolation limits blast radius if this happens; it does not prevent it. Documented non-goal, not to be fixed by reintroducing Wayland/GNOME work.
4. Future upgrade path (out of scope now): Path B requires privilege separation first (dedicated low-privilege service account for FastAPI with Docker and sudo group membership removed), then an OS-level authorization chokepoint (Polkit or sudo-gated broker). Do not attempt B without that prerequisite.

## 1. Explicit approval flow

**Principle:** FastAPI's browser review and its app-DB `approved` status are informational UX only. They are never authorization. The broker revalidates the actual operation itself against its own policy before anything runs.

### 1.1 Proposal shape (immutable)
FastAPI persists an immutable proposal for every model-requested operation:
- command execution: exact executable identifier, argv array, working directory, project/grant ID, snapshot ID + digest, policy profile, conversation ID, proposal ID, canonical payload hash.
- file-change batch: relative paths, operation types, diffs/content, original hashes, proposed content, project/grant ID, proposal ID, canonical payload hash.

The proposal is created with status `pending` in the FastAPI database. That status row is **not** an authorization token and the broker never reads it as one.

### 1.2 Browser review (UX only, not authorization)
The browser shows the exact operation to the user:
- command: exact `argv`, working directory, constraints (no network, read-only snapshot, timeout, resource caps).
- file changes: exact project, relative paths, operation types, diffs/deletions, affected-file count.

The browser may present approve/reject actions, but the resulting action is a **user-intent signal** that FastAPI forwards to the broker. FastAPI cannot supply an `approved=true` assertion as proof, and the browser holds no signing key and talks to no broker/helper socket directly.

### 1.3 Broker revalidation (the authority)
On receipt of a user-intent submission for an operation, the broker:
1. Reconstructs/validates the exact operation from the immutable payload and canonical hash — not from the model's description or browser summary.
2. Checks the executable/argv against its own executable allowlist (section 2).
3. Checks the snapshot/grant binding (section 5).
4. Independently applies broker-owned policy (executable, image, snapshot, network, resource, timeout, output restrictions).
5. Only then issues a one-time signed ticket bound to this exact operation (section 4).

A duplicate request, changed arguments, snapshot, image, working directory, environment, or resource policy invalidates the ticket. Closing/dismissal/timing out/missing desktop session creates no ticket.

### 1.4 File-change approval sequence
1. Model proposes file operations; FastAPI validates shape and persists an immutable proposal (status informational only).
2. Browser displays the exact diff/batch; user approves or rejects.
3. If approved, FastAPI forwards proposal ID, grant ID, operation IDs, and canonical payload hash to the broker/project-write path. No `approved` flag is accepted as proof.
4. The write path reloads/validates the exact operation from the validated payload, rechecks the grant and current file hashes, and applies the batch only after an explicit user confirmation.
5. Apply is atomic/all-or-rollback; changed-file results return as ordinary file proposals requiring the same approval sequence to be applied to the working tree.

## 2. Executable/argument allowlist

### 2.1 What the agent may request
The broker maintains an allowlist of executables the agent may ever request, defined by **absolute path + fixed argv schema**, not by name alone. Candidate initial allowlist (read-only coding-lab safe set, to be tightened by the operator):
- `git` — read-only operations only (`status`, `diff`, `log`, `show`, `branch --list`, `rev-parse`); no push/fetch/remote/write.
- `python` / `python3` — execute a single read-only script or module passed via stdin/temp file; no `--install`, no network.
- `ruff`, `pytest`, `node` — read-only lint/test against the project snapshot.

No shell (`sh`, `bash`, `zsh`), no package managers (`pip`, `npm`, `apt`), no arbitrary command strings.

### 2.2 Argument policy
- `shell=False` always; argv passed as an array, never a command string.
- Per-executable allowed flags/arguments enumerated in config; anything not enumerated is rejected.
- No shell metacharacters, no `$()`, backticks, redirects, or env injection through argv.

### 2.3 Definition and updates
- Allowlist is defined in a broker-owned config file (JSON/YAML), versioned with the broker deployment.
- Updated only by an operator/operator-initiated config change followed by a broker restart — **never** through the FastAPI API or by the model.
- A non-allowlisted executable or argument results in a **hard reject** (HTTP 403/400, recorded in audit log), never a warning, never a prompt to allow, never a fallback.

## 3. Rootless OCI execution sandbox

### 3.1 Runtime choice: rootless Podman (primary)
Use **rootless Podman** as the container runtime.
- No daemon; containers run under the invoking UID; no rootful Docker socket dependency.
- The host currently has `/usr/bin/docker` and a rootful `/var/run/docker.sock` (root:docker, 0660) with the interactive account (UID 1000) in the `docker` group (983). A FastAPI/broker process running under the interactive UID inherits that group and therefore has root-equivalent access to the rootful socket. Rootless Docker run under that same UID is **not** a privilege boundary here.
- Rootless Docker rootless mode remains an alternative only if the broker later runs under a dedicated low-privilege service account (Path B prerequisite, out of scope now). Under Path A, Podman avoids the rootful-socket inheritance problem entirely.

### 3.2 Disposable per-operation project snapshot
- Each execution gets a fresh container built from a **read-only bind mount of only the granted project subset** (per the Option D grant, section 5).
- Snapshot is created per operation from the current grant-bound file set; a sanitized manifest digest is recorded and bound to the ticket.
- Container runs `--rm`; the filesystem is destroyed after the run. No persistent writable project layer inside the container; command-produced file changes are captured as a manifest and returned as file proposals (requiring the file-change approval sequence), not applied directly.

### 3.3 Confinement
- `--network=none` — no network access in the container.
- No host credential mounts: no `$HOME`, no `.env`, no SSH keys, no AWS/GCP credentials, no Docker socket, no `/var/run/docker.sock`, no rootful socket.
- The only mount is the read-only project snapshot at `/workspace`, plus a transient `tmpfs` scratch dir discarded after the run.
- Resource caps: memory limit, CPU limit, pids limit, hard timeout per operation.

## 4. Broker-side independent policy enforcement

### 4.1 Independence from FastAPI state
The broker is a separate process with its own policy config (allowlist, resource limits, path grants, ticket key). It does **not** read FastAPI's SQLite `approved` column as authorization. It validates the ticket's cryptographic bindings and its own policy only. FastAPI persists results but cannot fabricate a valid ticket without the broker key.

### 4.2 Ticket format
```
tick_<base64url(nonce 16B)>.<base64url(header)>.<base64url(signature)>
```
Header (JSON): operation hash, executable, argv hash, working directory, snapshot digest, grant ID, conversation ID, proposal ID, issued_at, expiry (TTL), policy hash.
Signature: HMAC-SHA256 (broker-only key) over `header.payload`, or Ed25519 signature with a broker-held key.

### 4.3 Semantics
- **Freshness/generation:** ticket valid only within its TTL (default 5 minutes) from `issued_at`; expired tickets are rejected.
- **One-use:** the broker atomically marks the ticket consumed (single-writer journal / compare-and-swap) *before* starting execution. A duplicate request for the same ticket returns the recorded status; it never starts a second command.
- **Replay/binding:** any change to arguments, snapshot digest, image, working directory, environment, or resource policy invalidates the ticket because these are bound in the signed header.
- A valid signature cannot broaden broker-configured restrictions.

## 5. Project-read grant model (Option D)

### 5.1 Grant scope
Each project-read grant specifies:
- **Path allowlist:** relative paths within the selected project that are readable; absolute paths and paths outside the project are rejected.
- **Denylist:** `.env`, common key/credential files, `.git`, and other sensitive paths are always excluded regardless of allowlist.
- **Per-file size cap** and **total byte budget** per grant (bounds what can be read and sent to the provider).
- **Expiry:** grant TTL after which reads are denied.
- **Revocation:** revocable via revocation list or grant version bump; revocation is immediate and broker-enforced.
- Grant is revoked on project change (narrowly scoped to the selected project only; never the user's whole home).

### 5.2 Audit logging
Append-only, broker-owned audit log records every file actually read:
- path, size, bytes read, timestamp, grant ID, conversation ID, and whether the content was sent to the model provider.
- Log is immutable/append-only; FastAPI cannot edit or delete entries.

## 6. Fail-closed behavior

Every component defaults to **deny**; the default when anything is uncertain is "no operation occurs":

| Component | Failure mode | Default behavior |
|---|---|---|
| Sandbox runtime | Podman unavailable or container cannot start | No operation; error returned, nothing runs |
| Broker | Unreachable or crashes | No ticket issued; no execution |
| Ticket | Invalid, expired, already consumed, or signature mismatch | Hard reject; no execution |
| Allowlist | Executable or argument not enumerated | Hard reject (403/400), never a warning |
| Grant | Expired, revoked, or byte budget exhausted | Read denied |
| Snapshot | Digest/grant binding mismatch | Ticket invalidated; no execution |
| Approval signal | Missing, dismissed, or timed out | No ticket; no operation |

The system never falls back to "run anyway" or "warn and proceed."

## 7. What this explicitly does NOT protect against (non-goals)

Restated at the implementation level so it is documented alongside the code, not only in the design decision:

- **Compromised FastAPI:** can still forge the "user approved" signal in the browser round-trip under Path A; execution isolation limits blast radius (allowlist, rootless sandbox, no network/creds, one-use tickets) but does not prevent a forged approval. Explicit non-goal.
- **Compromised browser JavaScript:** not an authorization boundary; no browser-held keys or direct broker access.
- **Malicious software already running as the desktop UID:** shares the interactive identity; outside Path A scope.
- **Confidentiality of file content:** Option D makes no claim that content is secret from FastAPI, the browser, or the model provider; it only limits scope, volume, duration, and audits/revokes reads.
- **Privilege separation / Path B:** no dedicated service account, no Polkit, no sudo-gated broker, no rootless-Docker service account. Not attempted until the FastAPI UID/privilege prerequisite is in place.

## Verification of preconditions (read-only observations)

- Repository branch `main`, HEAD `81f99de8b66e6368181895e43947ff9d1d05ea79`; working tree clean prior to this plan; no staged or uncommitted changes from this pass.
- Host has `/usr/bin/docker` only; `podman` is not installed. Rootful `/var/run/docker.sock` (root:docker, 0660) exists; interactive UID 1000 is in `docker` (983) and `sudo` (27). No rootless socket at `/run/user/1000/docker.sock`. These facts support rootless Podman as the Path A runtime and confirm rootless Docker under the interactive UID is not a boundary (see section 3).
- Existing app files referenced for integration points: `app/main.py`, `app/filesystem.py`, `app/config.py` (`PUTER_LAB_DATA_DIR`, `experiments.sqlite3`), `app/database.py`, `app/static/agent.mjs`, `app/static/app.js`.

## Git state confirmation

This pass produced a planning document only under `docs/audit/`. No application code, tests, permissions, or services were modified. Git HEAD and branch are unchanged:
- Branch: `main`
- HEAD: `81f99de8b66e6368181895e43947ff9d1d05ea79`
- Working tree contains only the new audit report; no prior HEAD or branch was altered.
