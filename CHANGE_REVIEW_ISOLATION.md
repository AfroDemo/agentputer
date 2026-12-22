# Change-Review Isolation (Cross-Conversation Dock Leak)

**Date:** 2026-12-22
**Project:** `/media/afrodemoz/Zengwe/products/AI/agents/puterjs`
**Scope:** Frontend-only fix so a new/opened conversation's change-review dock never displays another conversation's pending proposals. Project-wide Change history inbox + pending indicator retained; proposals remain project-isolated. No backend, REST, or migration changes.
**Status:** Implemented (uncommitted, pending review). No commits.

---

## 1. Executive summary

`loadChangeHistory()` previously built the change-review dock from project-wide proposal summaries across **all** conversations, and its callers passed no `conversation_id`. As a result, creating or opening a conversation could display a previous conversation's pending proposals in that conversation's dock.

The backend already scoped correctly: `GET /api/change-proposals?conversation_id=X` returns X only. The fix is frontend scoping plus a project-wide inbox so nothing is lost:

- **Dock (`state.changeProposals`)** = active conversation only. `loadChangeReview(conversationId)` fetches `GET /api/change-proposals?conversation_id=<id>` and renders only that conversation's proposals. Creating/opening a conversation resets the dock (`resetChangeReviewContext`).
- **Inbox (`state.proposalSummaries`)** = project-wide (no `conversation_id`), pending-first, with per-conversation labels and a pending count. Clicking a proposal from a non-active conversation opens a **read-only inspection panel** with a "Switch to …" action instead of mutating the dock; the active conversation's proposals are reviewed/approved in the dock.
- **State guards** (`contextRevision`, `recentProposalIds`) prevent stale concurrent-switch responses and keep acted-on (applied) proposals visible in the active dock after a refetch drops them.

This is frontend-only; the approval/hash/atomic/rollback semantics and all API contracts are unchanged.

---

## 2. Root cause

- `loadChangeHistory()` assembled the dock from `GET /api/change-proposals` (no `conversation_id`), i.e. every conversation's proposals in the selected project.
- Callers (`createConversation`, `openConversation` with a backwards conditional, `selectProject`, `deleteConversation`, `refresh`, `initialize`) did not scope the request to the target conversation, and did not reset the dock.
- The data model already had `change_proposals.conversation_id` (FK → `conversations.id`, `ON DELETE CASCADE`) and the list/detail/action responses carried `conversation_id`, so the information needed for correct scoping already existed — the frontend simply ignored it per-view.

---

## 3. What changed

### `app/static/change-review-isolation.mjs` (new, DOM-free helpers)
- `isPendingStatus`, `isPendingSummary`
- `selectDockProposalIds(summaries, conversationId, recentProposalIds)` — dock IDs for one conversation (proposed/approved/rejected/failed/rolled_back that are pending OR in recent), excluding all other conversations
- `isStaleDockUpdate(activeConversationId, requestedConversationId)` — concurrent-switch guard (`true` when active ≠ requested, including active === null)
- `summarizeProposals(proposals, conversationId)` — `{total, pending}` for one conversation
- `groupProposalsByConversation(proposals)` — Map<conversationId, {total, pending}>
- `sortInbox(proposals)` — pending-first, deterministic tie-break
- `isPendingOperation(operation)` — proposed/approved needs attention
- `pendingOperationIds(proposals)` — pending operation ids (the hide snapshot)
- `pendingProposalCount(proposals)` — number of proposals with pending work
- `resolveDockVisibility(proposals, manual)` — auto/manual visibility decision; a manual hide reopens only on genuinely new pending work

### `app/static/app.js`
- **State:** `contextRevision` (monotonic guard), `recentProposalIds` (Set), `activeConversationTotal/Pending`, plus `changeReviewOpen` (effective visibility), `changeReviewManual` (Map<conversationId, { open, pendingIds }> for per-conversation Hide/Show), `expandedProposals`/`expandedDiffs`.
- **`resetChangeReviewContext()`** — clears dock, recent ids, and resets conversation-scoped views when the active conversation changes.
- **`proposalBelongsToActive(proposal)`** — scopes a proposal to the active conversation.
- **Guarded `showProposalDetails(proposalId)`** — only opens details for the active conversation; otherwise routes to inspection.
- **`loadChangeReview(conversationId)`** — fetches `?conversation_id=<id>`, bumps/validates `contextRevision`, keeps `recentProposalIds`, renders dock. Discards stale responses.
- **`loadChangeInbox()`** — fetches project-wide summaries (no `conversation_id`), updates the pending badge and `change-history-list` (pending-first, per-conversation labels).
- **`loadChangeHistory()` (combined)** — on full refresh, loads both inbox and (when a conversation is active) the dock, preserving `recentProposalIds` on partial (`full:false`) refreshes.
- **`afterProposalAction(proposal)`** — applies the result to the active conversation, refreshes inbox + dock, updates pending counts.
- **`showInspection(proposal)`** — read-only panel for a non-active conversation's proposal with a "Switch to …" action.
- **`onHistoryEntryClick(proposalId)`** — routes to the dock (active) or inspection (non-active).
- **`reportBulkResult(...)`** — reports per-item outcomes for bulk approve/reject.
- **`renderChangeHistory()` / `renderChangeReview()` / `renderChangeReviewActions()`** — inbox renders project-wide pending-first; dock renders active conversation only.
- **`approveAllChanges` / `rejectAllChanges`** — per-item isolated (each proposal's operations handled independently; failures reported without aborting siblings).
- **`runChangeAction()`** → `afterProposalAction`; **`proposeChangesFromModel()`** → `loadChangeInbox`.
- **Callers:** `openConversation`, `createConversation`, `selectProject`, `deleteConversation`, `refresh`, `initialize` now scope the dock to the target conversation and reset context as appropriate.

### `app/static/index.html`
- Added `#change-history-group`, `#change-history-pending` (pending indicator), and `#change-history-inspection` (read-only inspection panel with "Switch to …").

### `app/static/styles.css`
- Added `.change-history-entry.is-pending::before`, `.change-history-conversation`, pending/inspection/diff/switch rules.

### Backend / DB
- **No changes.** The existing `change_proposals.conversation_id` FK, list filtering (`?conversation_id=`), and flat summaries already supported the fix.

---

## 4. Ownership model

| Surface | Scope | Data source | User action |
|---------|-------|-------------|-------------|
| Change-review dock | Active conversation only | `GET /api/change-proposals?conversation_id=<active>` | Approve/Reject/Undo/Approve-all/Reject-all |
| Change history inbox | Project-wide (selected project) | `GET /api/change-proposals` (no `conversation_id`) | Inspect (active → dock; other → read-only + Switch) |

Pending proposals are never hidden: the inbox counts and lists them project-wide, and the active conversation's pending items appear in the dock. Foreign-conversation proposals are never applied from the dock.

---

## 5. Preserved contracts (no regressions)

- **Backend/REST unchanged:** no endpoint, schema, or route added/removed/renamed; `change_proposals.conversation_id` FK already existed; no migration.
- **Approval flow:** `POST /api/change-proposals`, `POST /api/change-proposals/{id}/approve`, `POST /api/change-proposals/{id}/operations/{opId}/{approve|reject|undo}` — unchanged.
- **Hash verification + atomic apply/rollback/undo** remain server-side in `apply_proposal_operations` / `ProjectFilesystem`.
- **Agent loop contract:** `onProposal` → `Promise<Map<tool_call_id, result>>` → agent loop resumes; `proposeChangesFromModel` still resolves the waiter.
- **Same-origin enforcement** (`require_browser_action`, TrustedHostMiddleware) untouched.
- **Bulk actions:** per-item isolated; unrelated proposals are not affected by a failure in one item.

---

## 6. Tests / verification

New tests:
- `tests/test_change_proposal_isolation.py` (7 tests, API-level): new conversation excludes prior pending; returning restores pending; switching does not delete pending; project isolation between two projects; approve/reject scoped to their conversation; pending persists across refetch; inbox project-wide vs dock conversation-scoped.
- `tests/change-review-isolation.test.mjs` (16 tests, node:test): dock excludes/includes per conversation; recent keeps applied; stale concurrent-switch guard; inbox grouping/pending counts; empty conversation; inbox pending-first ordering; dock auto-hide/open/close rules; manual Hide/Show per conversation; pending-ID snapshot reopens only on genuinely new pending work; status-change/removal alone does not reopen; manual-open-then-resolved collapses and clears; shown-empty opens when pending arrives.

Results:
- `python3 -m pytest -q` — **65 passed** (unchanged), 0 failed.
- `node --test tests/*.test.mjs` — **30 passed** (14 prior + 16 isolation), 0 failed.
- `node --check app/static/app.js` and `node --check app/static/change-review-isolation.mjs` — OK.
- No lint/test scripts in `package.json` (no `package.json`), so the above are the canonical checks.

Scenario → test coverage (isolation + visibility):

| # | Scenario | Test |
|---|----------|------|
| 1 | New conversation dock excludes previous pending | pytest `test_new_conversation_dock_data_excludes_previous_pending`; node `new conversation's dock excludes…` |
| 2 | Returning to a conversation restores its pending | pytest `test_returning_to_conversation_restores_pending`; node `returning to a conversation restores…` |
| 3 | Switching does not delete pending | pytest `test_pending_proposals_are_not_deleted_by_switching` |
| 4 | Project isolation between projects | pytest `test_project_isolation_between_projects` |
| 5 | Approve/reject stay scoped | pytest `test_approval_and_rejection_stay_scoped_to_their_conversation` |
| 6 | Pending persists across refresh/refetch | pytest `test_pending_proposals_persist_across_refetch` |
| 7 | Inbox project-wide, dock conversation-scoped | pytest `test_inbox_is_project_wide_but_dock_is_conversation_scoped` |
| 8 | Concurrent switch discards stale response | node `concurrent switch: a stale response…` |
| 9 | Acted-on (applied) stays in active dock via recent ids | node `acted-on (applied) proposals stay…` |
| 10 | Empty conversation: zero totals / empty dock | node `empty conversation reports zero totals…` |
| 11 | Inbox sorts pending first | node `inbox sorts pending entries…` |
| 12 | Dock collapsed by default for empty conversation | node `auto: opens with pending work, collapses when empty…` |
| 13 | Manual Show/Hide works | node `empty: default collapsed…` / `manual preference is scoped…` |
| 14 | Manual preference does not leak across conversations | node `manual preference is scoped per conversation…` |
| 15 | New pending reopens a manually collapsed dock | node `hide: rejecting one of three stays hidden; a new fourth reopens` |
| 16 | Removing/status-change alone does not reopen | node `status change/removal within a multi-op proposal does not reopen` |
| 17 | Approving all collapses the dock | node `manual open with pending collapses and clears when all resolved` |

---

## 7. Known limitations / notes

- No DOM/E2E harness (no jsdom/playwright), so browser-only scenarios (full page refresh concurrency, rapid manual clicking) rely on the tested helpers + API-level scoping and need a manual browser spot-check.
- `recentProposalIds` is session-only; on page reload the dock re-renders from the conversation-scoped fetch, and acted-on items reappear only if still returned by the API (applied proposals in the active conversation are returned by the list, so they remain visible).
- The inspection panel is presentational; foreign-conversation proposals are never mutated from it (read-only + "Switch to …").
- The dock redesign (prior work) and this isolation fix are both uncommitted; review before any commit.

---

## 8. Next steps (after review)

- Commit only if/when explicitly authorized.
- If continuing the broader program: finish Phase 3 integration/reliability report (`INTEGRATION_PHASE3.md`) or the Phase 6 broker skeleton, per the governing scope.

---

## 9. Files touched

- `app/static/app.js` — conversation scoping, guards, inbox, inspection, isolated bulk actions, callers, plus dock auto-visibility/manual Hide/Show (`changeReviewManual`, toggle label, `resolveDockVisibility`).
- `app/static/change-review-isolation.mjs` — pure helpers (new): scoping/staleness/inbox plus visibility decision (`resolveDockVisibility`, `pendingOperationIds`, `isPendingOperation`, `pendingProposalCount`).
- `app/static/index.html` — change-history group/pending/inspection markup.
- `app/static/styles.css` — inbox/inspection/pending styles.
- `tests/test_change_proposal_isolation.py` — API-level isolation tests (new).
- `tests/change-review-isolation.test.mjs` — helper/staleness/inbox tests (new).
- `docs/PROJECT_ARCHITECTURE.md` — §10/§11/§12/§15/§20 updated for the dock/inbox ownership model and new modules.
- `CHANGE_REVIEW_ISOLATION.md` — this report.
- No changes to `app/main.py`, `app/database.py`, `app/filesystem.py`, or any migration.