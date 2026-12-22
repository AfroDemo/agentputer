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

export function isPendingOperation(operation) {
  return isPendingStatus(operation?.status);
}

function proposalOperations(proposal) {
  return proposal?.operations ?? proposal?.proposal?.operations ?? [];
}

function proposalId(proposal) {
  return proposal?.proposal?.id ?? proposal?.id;
}

export function pendingOperationIds(proposals) {
  const ids = new Set();
  for (const proposal of proposals || []) {
    for (const operation of proposalOperations(proposal)) {
      if (isPendingOperation(operation) && operation.id != null) ids.add(operation.id);
    }
  }
  return [...ids].sort((a, b) => String(a).localeCompare(String(b)));
}

export function pendingProposalCount(proposals) {
  const ids = new Set();
  for (const proposal of proposals || []) {
    if (proposalOperations(proposal).some(isPendingOperation)) ids.add(proposalId(proposal));
  }
  return ids.size;
}

export function resolveDockVisibility(proposals, manual = null) {
  const pendingIds = pendingOperationIds(proposals);
  const pendingExists = pendingIds.length > 0;
  const proposalsExist = (proposals || []).length > 0;
  const pendingProposals = pendingProposalCount(proposals);

  let open;
  let record = null;
  let clearManual = false;

  if (!manual || manual.open === null || manual.open === undefined) {
    open = pendingExists;
  } else if (manual.open) {
    if (pendingExists) {
      open = true;
      record = { open: true, pendingIds };
    } else if (manual.pendingIds && manual.pendingIds.length > 0) {
      open = false;
      clearManual = true;
    } else {
      open = true;
      record = { open: true, pendingIds: [] };
    }
  } else {
    if (!pendingExists) {
      open = false;
      clearManual = true;
    } else {
      const hidden = new Set(manual.pendingIds || []);
      const hasNew = pendingIds.some((id) => !hidden.has(id));
      if (hasNew) {
        open = true;
        record = { open: true, pendingIds };
      } else {
        open = false;
        record = { open: false, pendingIds: manual.pendingIds || [] };
      }
    }
  }

  if (clearManual) record = null;
  return { open, pendingExists, proposalsExist, pendingIds, pendingProposals, record, clearManual };
}