import test from "node:test";
import assert from "node:assert/strict";

import {
  groupProposalsByConversation,
  isPendingSummary,
  isStaleDockUpdate,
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