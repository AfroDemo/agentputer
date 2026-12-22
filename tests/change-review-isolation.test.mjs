import test from "node:test";
import assert from "node:assert/strict";

import {
  groupProposalsByConversation,
  isPendingOperation,
  isPendingSummary,
  isStaleDockUpdate,
  pendingOperationIds,
  resolveDockVisibility,
  selectDockProposalIds,
  sortInbox,
  summarizeProposals,
} from "../app/static/change-review-isolation.mjs";

const CONV_A = "conversation-a";
const CONV_B = "conversation-b";

// Mirrors the shape returned by GET /api/change-proposals (summaries).
function summaries() {
  return [
    { id: "a-1", conversation_id: CONV_A, status: "proposed" },
    { id: "a-2", conversation_id: CONV_A, status: "proposed" },
    { id: "a-3", conversation_id: CONV_A, status: "applied" },
    { id: "b-1", conversation_id: CONV_B, status: "proposed" },
  ];
}

test("new conversation's dock excludes another conversation's pending proposals", () => {
  const dock = selectDockProposalIds(summaries(), CONV_B, []);
  assert.deepEqual(dock, ["b-1"]);
  assert(!dock.includes("a-1"));
  assert(!dock.includes("a-2"));
  assert(!dock.includes("a-3"));
});

test("returning to a conversation restores its pending proposals and not others", () => {
  const dock = selectDockProposalIds(summaries(), CONV_A, []).sort();
  assert.deepEqual(dock, ["a-1", "a-2"]);
  assert(!dock.includes("b-1"));
});

test("acted-on (applied) proposals stay in the active dock via recent ids", () => {
  const dock = selectDockProposalIds(summaries(), CONV_A, ["a-3"]);
  assert(dock.includes("a-3"));
  assert(dock.includes("a-1"));
  assert(dock.includes("a-2"));
  assert(!dock.includes("b-1"));
});

test("concurrent switch: a stale response for the previous conversation is discarded", () => {
  // User opens A, a review request for A starts, then switches to B before it lands.
  assert.equal(isStaleDockUpdate(CONV_B, CONV_A), true);
  // A response for the conversation that is now active is fresh.
  assert.equal(isStaleDockUpdate(CONV_B, CONV_B), false);
  // No active conversation must not accept any conversation-specific dock update.
  assert.equal(isStaleDockUpdate(null, CONV_A), true);
});

test("inbox groups pending counts per conversation and totals project-wide", () => {
  const groups = groupProposalsByConversation(summaries());
  assert.deepEqual(groups.get(CONV_A), { total: 3, pending: 2 });
  assert.deepEqual(groups.get(CONV_B), { total: 1, pending: 1 });
  assert.equal(summaries().filter(isPendingSummary).length, 3);
});

test("empty conversation reports zero totals and an empty dock", () => {
  assert.deepEqual(summarizeProposals(summaries(), "conversation-empty"), { total: 0, pending: 0 });
  assert.deepEqual(selectDockProposalIds(summaries(), "conversation-empty", []), []);
});

test("inbox sorts pending entries before decided ones", () => {
  const ordered = sortInbox(summaries()).map((proposal) => proposal.id);
  assert.equal(ordered[0], "a-1");
  assert.equal(ordered[1], "a-2");
  assert.equal(ordered[2], "b-1");
  assert.equal(ordered[3], "a-3");
});

// --- Dock visibility (automatic + per-conversation manual) ---

// Full dock proposal shape: { proposal: { id }, operations: [{ id, status }] }.
function fullProposal(proposalId, statuses) {
  return {
    proposal: { id: proposalId, conversation_id: "conversation-a" },
    operations: statuses.map((status, index) => ({ id: `${proposalId}-op${index}`, status })),
  };
}

test("auto: opens with pending work, collapses when empty or all decided", () => {
  assert.equal(resolveDockVisibility([fullProposal("p1", ["proposed"])], null).open, true);
  assert.equal(resolveDockVisibility([fullProposal("p1", ["rejected"])], null).open, false);
  assert.equal(resolveDockVisibility([], null).open, false);
});

test("hide: rejecting one of three stays hidden; a new fourth reopens", () => {
  const three = [fullProposal("p1", ["proposed"]), fullProposal("p2", ["proposed"]), fullProposal("p3", ["proposed"])];
  const snapshot = pendingOperationIds(three);
  assert.equal(snapshot.length, 3);
  const hidden = { open: false, pendingIds: snapshot };

  // Reject p1: its operation leaves pending; the remaining two are a subset of the snapshot.
  const afterReject = [fullProposal("p1", ["rejected"]), fullProposal("p2", ["proposed"]), fullProposal("p3", ["proposed"])];
  const afterRejectResult = resolveDockVisibility(afterReject, hidden);
  assert.equal(afterRejectResult.open, false);
  assert.equal(afterRejectResult.clearManual, false);

  // A genuinely new proposal arrives -> reopen.
  const withNew = [...afterReject, fullProposal("p4", ["proposed"])];
  const reopened = resolveDockVisibility(withNew, afterRejectResult.record);
  assert.equal(reopened.open, true);
  assert.equal(reopened.record.open, true);
});

test("status change/removal within a multi-op proposal does not reopen", () => {
  const proposals = [fullProposal("p1", ["proposed", "proposed"]), fullProposal("p2", ["proposed"])];
  const hidden = { open: false, pendingIds: pendingOperationIds(proposals) };
  // Reject one op of p1; its other op and p2's op are still the same snapshot ids.
  const after = [fullProposal("p1", ["proposed", "rejected"]), fullProposal("p2", ["proposed"])];
  assert.equal(resolveDockVisibility(after, hidden).open, false);
});

test("empty: default collapsed, manual show expands, manual hide collapses and clears", () => {
  assert.equal(resolveDockVisibility([], null).open, false);
  const shownEmpty = resolveDockVisibility([], { open: true, pendingIds: [] });
  assert.equal(shownEmpty.open, true);
  assert.equal(shownEmpty.record.open, true);
  const hiddenEmpty = resolveDockVisibility([], { open: false, pendingIds: [] });
  assert.equal(hiddenEmpty.open, false);
  assert.equal(hiddenEmpty.clearManual, true);
});

test("manual open with pending collapses and clears when all resolved", () => {
  const shown = resolveDockVisibility([fullProposal("p1", ["proposed"])], { open: true, pendingIds: ["p1-op0"] });
  assert.equal(shown.open, true);
  const resolved = resolveDockVisibility([fullProposal("p1", ["applied"])], { open: true, pendingIds: ["p1-op0"] });
  assert.equal(resolved.open, false);
  assert.equal(resolved.clearManual, true);
  assert.equal(resolved.record, null);
});

test("manual closed with the same pending ids stays closed and keeps the snapshot", () => {
  const two = [fullProposal("p1", ["proposed"]), fullProposal("p2", ["proposed"])];
  const snapshot = pendingOperationIds(two);
  const result = resolveDockVisibility(two, { open: false, pendingIds: snapshot });
  assert.equal(result.open, false);
  assert.equal(result.clearManual, false);
  assert.deepEqual(result.record.pendingIds, snapshot);
});

test("new pending while manually open stays open and refreshes the snapshot", () => {
  const shown = resolveDockVisibility([fullProposal("p1", ["proposed"])], { open: true, pendingIds: ["p1-op0"] });
  assert.equal(shown.open, true);
  const withTwo = [fullProposal("p1", ["proposed"]), fullProposal("p2", ["proposed"])];
  const refreshed = resolveDockVisibility(withTwo, shown.record);
  assert.equal(refreshed.open, true);
  assert.deepEqual(refreshed.record.pendingIds, pendingOperationIds(withTwo));
});

test("manually shown empty dock opens when pending arrives", () => {
  const emptyShown = resolveDockVisibility([], { open: true, pendingIds: [] });
  assert.equal(emptyShown.open, true);
  const withPending = resolveDockVisibility([fullProposal("p1", ["proposed"])], emptyShown.record);
  assert.equal(withPending.open, true);
});

test("manual preference is scoped per conversation (no cross-talk)", () => {
  const a = [fullProposal("a1", ["proposed"])];
  const b = [fullProposal("b1", ["proposed"])];
  const aHidden = { open: false, pendingIds: pendingOperationIds(a) };
  const bHidden = { open: false, pendingIds: pendingOperationIds(b) };
  assert.equal(resolveDockVisibility(a, aHidden).open, false);
  assert.equal(resolveDockVisibility(b, null).open, true);
  assert.equal(resolveDockVisibility(b, bHidden).open, false);
  assert.equal(resolveDockVisibility(a, null).open, true);
});