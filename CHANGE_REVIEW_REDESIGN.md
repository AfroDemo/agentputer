# Change-Review Dock Redesign

**Date:** 2026-12-22
**Project:** `/media/afrodemoz/Zengwe/products/AI/agents/puterjs`
**Scope:** Frontend-only redesign of the oversized "Review changes" card into a compact, collapsible IDE-style dock.
**Status:** Implemented (uncommitted, pending review). No backend or REST changes.

---

## 1. Executive summary

The change-review UI previously rendered every proposed change as a tall, always-expanded card with a per-card "Approve all changes" button, forcing the user to scroll a large stacked list and making the approval surface visually heavy compared to the rest of the app.

This redesign collapses each proposal into a compact `<details>` group and the dock itself into a single collapsible toggle that shows a one-line summary/status. Operations expand on demand, diffs are hidden behind a nested disclosure, and bulk approve/reject actions move to a footer bar. The backend approval contract, hash verification, atomic apply/rollback/undo, and all `/api/*` routes are preserved exactly.

---

## 2. What changed

### `app/static/index.html`
- Replaced the old `#change-review` card markup (~lines 149-156) with a toggle-controlled dock:
  - `#change-review-toggle` (`aria-expanded`, `aria-controls="change-review-body"`) containing `#change-review-summary`, `#change-review-status`, and a `#change-review-chevron`.
  - `#change-review-body` (initially `hidden`) wraps `#change-proposal-list` and `#change-review-actions`.
- Kept the stable ids `change-review` and `change-review-status` so any external references still resolve.

### `app/static/app.js`
- Added element refs: `changeReviewToggle`, `changeReviewBody`, `changeReviewSummary`, `changeReviewActions`.
- Added state: `changeReviewOpen: null`, `changeReviewToggled: false`, `expandedProposals: new Set()`, `expandedDiffs: new Set()`.
- Replaced `renderChangeProposal` with `operationRank` + `proposalTotals` + a new `renderChangeProposal` that renders a `<details>` group (`group.open = state.expandedProposals.has(id) || isPending`) and delegates operation rows to `renderChangeOperation(proposal, operation)`.
- New `renderChangeOperation` emits `.change-operation-line` (path, kind badge, +/- counts) with a nested `.change-operation-details` for diff/content/error/actions. Removed the per-card "Approve all changes" button.
- Replaced `renderChangeReview` with a collapsible version (`shouldOpen = !state.changeReviewToggled ? anyPending : state.changeReviewOpen`) and added `renderChangeReviewActions`, `approveAllChanges()`, `rejectAllChanges()`.
- Bulk approve calls `POST /api/change-proposals/{id}/approve` only for fully-proposed proposals; bulk reject re-fetches each proposal then calls `POST /api/change-proposals/{id}/operations/{opId}/reject` per proposed operation. Both set `pendingChangeActions.has("all")` and call `showProposalDetails`.
- Added a click listener on `#change-review-toggle` after the `historyToggle` listener: sets `changeReviewToggled = true`, flips `changeReviewOpen`, updates `aria-expanded` and the body `hidden`.
- `runChangeAction` already handles `approve-all` (`/approve`) and `${proposalId}:all` (per-operation `/approve`); unchanged and still correct. Bulk actions therefore reuse the same endpoints.

### `app/static/styles.css`
- Replaced the old dock block (~lines 292-330) with new classes: `.change-review-toggle`, `.change-review-body`, `.change-review-summary`, `.change-review-chevron`, `.change-operation-line`, `.change-operation-path`, `.change-operation-kind`, `.change-operation-counts`, `.change-operation-details`, `.change-proposal-title`, `.change-proposal-meta`.
- `.change-review-body` is `max-height: 40vh` with internal scrolling; collapsed state is `hidden`.
- Removed obsolete override blocks that referenced `.change-operation-heading`, `.change-line-count`, `.change-proposal-card > .button`, and the duplicate `.change-diff-wrap` rules.
- Updated the `.change-operation-done` override to target `.change-operation-line` / `.change-operation-path` / `.change-operation-counts` instead of the old heading/line-count classes.
- File is 447 lines (down from 452); no obsolete dock classes remain.

---

## 3. Behavior / UX

- **Collapsible dock:** a single header row shows the icon, "Review changes", an operation-count summary, the status chip, and a chevron that rotates when open. Clicking toggles the body; `aria-expanded` and `hidden` stay in sync.
- **Default open:** when the user has not toggled the dock manually (`changeReviewToggled === false`), it opens automatically if any proposal is pending. After the first manual toggle, the user's choice persists for the session.
- **Proposal groups:** each proposal is a `<details>` group. Pending proposals default open; decided/rejected/failed/applied proposals can be collapsed. The header shows title + operation-count meta.
- **Operation rows:** one line per operation (path, kind, added/removed counts). Expand for the diff, full content preview, validation error, and per-operation Approve/Reject/Undo actions.
- **Bulk actions:** a footer bar with "Reject all" and "Approve all", disabled when there is nothing pending/approvable or while a bulk action is in flight. "Approve all" confirms, then approves each fully-proposed proposal; "Reject all" confirms, re-fetches each proposal, and rejects each proposed operation.

---

## 4. Preserved contracts (no regressions)

- **Backend/REST unchanged:** no FastAPI endpoint, request/response schema, or route added/removed/renamed.
- **Approval flow:** `POST /api/change-proposals` (propose), `POST /api/change-proposals/{id}/approve` (bulk or via per-operation approve-all), `POST /api/change-proposals/{id}/operations/{opId}/{approve|reject|undo}`.
- **Hash verification + atomic apply/rollback/undo** remain entirely server-side in `apply_proposal_operations` / `app/main.py`.
- **Agent loop contract:** `onProposal` → `Promise<Map<tool_call_id, result>>` → agent loop resumes (see architecture doc §17); frontend still resolves the waiter via `proposeChangesFromModel`.
- **Same-origin enforcement** (`require_browser_action`) untouched.

---

## 5. Verification

- `node --check app/static/app.js` — passes.
- `python3 -m pytest -q` — **57 passed**.
- `node --test tests/*.test.mjs` — **14 passed** (14/14).
- No lint/test scripts exist in `package.json` (no `package.json` in repo), so the commands above are the canonical checks.
- No backend, `database.py`, `agent.mjs`, or test files were modified for this change.

---

## 6. Known limitations / notes

- The dock is purely presentational state in `app.js`; it does not alter server-side approval semantics. If the page reloads, `renderChangeReview` re-opens based on pending proposals and the persisted `expandedProposals`/`expandedDiffs` sets reset (they are session-only).
- Diffs remain capped at `max-height: 220px` with internal scrolling, same as before.
- `color-mix()` is used for the toggle hover; this requires a modern browser (same constraint as other modern CSS in the app).

---

## 7. Next steps (after review)

- Commit only if/when explicitly authorized.
- If continuing the broader program: finish Phase 3 integration tests/report (`INTEGRATION_PHASE3.md`) or the Phase 6 broker skeleton, per the governing scope.

---

## 8. Files touched

- `app/static/index.html` — dock markup.
- `app/static/app.js` — rendering, state, bulk actions, toggle listener.
- `app/static/styles.css` — dock styling; obsolete class removal.
- `docs/PROJECT_ARCHITECTURE.md` — §10 file-change proposal note and §15 roadmap item updated.
- `CHANGE_REVIEW_REDESIGN.md` — this report.