// Pure helpers for conversation-scoped change proposals.
// Kept framework-free so the isolation rules can be unit-tested without a DOM.

export function isPendingStatus(status) {
  return status === "proposed" || status === "approved";
}

export function isPendingSummary(proposal) {
  return isPendingStatus(proposal?.status);
}

// Proposal ids that belong in the active conversation's review dock: every pending
// proposal in that conversation plus any the user has acted on this session (recent).
// Proposals from other conversations are never included.
export function selectDockProposalIds(summaries, activeConversationId, recentIds = []) {
  if (!activeConversationId) return [];
  const active = summaries.filter((proposal) => proposal.conversation_id === activeConversationId);
  const ids = new Set(active.filter(isPendingSummary).map((proposal) => proposal.id));
  for (const id of recentIds) {
    if (active.some((proposal) => proposal.id === id)) ids.add(id);
  }
  return [...ids];
}

// True when a response captured for one conversation must not overwrite the current one.
export function isStaleDockUpdate(activeConversationId, requestedConversationId) {
  return activeConversationId !== requestedConversationId;
}

export function summarizeProposals(summaries, conversationId = null) {
  const scoped = conversationId === null
    ? summaries
    : summaries.filter((proposal) => proposal.conversation_id === conversationId);
  return {
    total: scoped.length,
    pending: scoped.filter(isPendingSummary).length,
  };
}

export function groupProposalsByConversation(summaries) {
  const groups = new Map();
  for (const proposal of summaries) {
    const conversationId = proposal.conversation_id;
    if (!groups.has(conversationId)) groups.set(conversationId, { total: 0, pending: 0 });
    const group = groups.get(conversationId);
    group.total += 1;
    if (isPendingSummary(proposal)) group.pending += 1;
  }
  return groups;
}

export function sortInbox(summaries) {
  return [...summaries].sort((a, b) => {
    const aPending = isPendingSummary(a) ? 0 : 1;
    const bPending = isPendingSummary(b) ? 0 : 1;
    if (aPending !== bPending) return aPending - bPending;
    return String(b.updated_at || "").localeCompare(String(a.updated_at || ""));
  });
}