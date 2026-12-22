import { runAgentTurn } from "./agent.mjs";
import {
  createModelCatalogue,
  filterModels,
  metadataValue,
  modelIdentifier,
  modelLabel,
  modelMetadataRows,
  nextTheme,
  readModelSelection,
  THEME_CYCLE,
  toolCallingStatus,
  writeModelSelection,
} from "./catalogue.mjs";
import {
  isPendingOperation,
  isPendingSummary,
  isStaleDockUpdate,
  pendingOperationIds,
  resolveDockVisibility,
  selectDockProposalIds,
  sortInbox,
  summarizeProposals,
} from "./change-review-isolation.mjs";

let browserStorage = null;
try {
  browserStorage = window.localStorage;
} catch {
  // Storage can be unavailable in restricted browser contexts.
}

const THEME_LABELS = { dark: "Dark", light: "Light", system: "System" };
const THEME_STORAGE_KEY = "kinu.theme";

function readTheme() {
  try {
    const theme = window.localStorage.getItem(THEME_STORAGE_KEY);
    return THEME_LABELS[theme] ? theme : "system";
  } catch {
    return "system";
  }
}

function writeTheme(theme) {
  try {
    window.localStorage.setItem(THEME_STORAGE_KEY, theme);
  } catch {
    // Storage can be unavailable; theme still works for this session.
  }
}

const state = {
  models: [],
  providers: [],
  catalogue: null,
  catalogueLoading: false,
  savedSelection: readModelSelection(browserStorage),
  theme: readTheme(),
  conversations: [],
  conversation: null,
  conversationId: null,
  messages: [],
  project: null,
  controller: null,
  progressTimer: null,
  progressPending: null,
  progressRevision: 0,
  progressError: null,
  toolActivities: new Map(),
  changeProposals: new Map(),
  proposalSummaries: [],
  recentProposalIds: new Set(),
  contextRevision: 0,
  activeConversationTotal: 0,
  activeConversationPending: 0,
  proposalWaiters: new Map(),
  pendingChangeActions: new Set(),
  changeReviewOpen: false,
  changeReviewManual: new Map(),
  expandedProposals: new Set(),
  expandedDiffs: new Set(),
  sidebarCollapsed: false,
};

let currentToolGroup = null;

const TOOL_LABELS = {
  read_file: "Read", list_directory: "List", search_files: "Search",
  get_project_structure: "Explore", get_file_info: "Inspect",
  create_file: "Create", edit_file: "Edit", apply_patch: "Edit", delete_file: "Delete",
};

const REVIEW_TOOLS = new Set(["create_file", "edit_file", "apply_patch", "delete_file"]);
let activityTimer = null;
let activityStart = 0;

function setActivity(text, { waiting = false } = {}) {
  const bar = document.querySelector("#activity");
  if (!bar) return;
  if (!text) {
    bar.hidden = true;
    clearInterval(activityTimer);
    activityTimer = null;
    return;
  }
  bar.hidden = false;
  bar.classList.toggle("waiting", waiting);
  document.querySelector("#activity-text").textContent = text;
  if (!activityTimer) {
    activityStart = Date.now();
    const tick = () => {
      document.querySelector("#activity-time").textContent =
        `${Math.floor((Date.now() - activityStart) / 1000)}s · Esc to stop`;
    };
    tick();
    activityTimer = setInterval(tick, 1000);
  }
}

const elements = {
  authButton: document.querySelector("#auth-button"),
  authStatus: document.querySelector("#status-auth"),
  backendStatus: document.querySelector("#status-backend"),
  browseProject: document.querySelector("#browse-project"),
  chatForm: document.querySelector("#chat-form"),
  catalogueStatus: document.querySelector("#catalogue-status"),
  conversationHeading: document.querySelector("#conversation-heading"),
  conversationList: document.querySelector("#conversation-list"),
  conversationStatus: document.querySelector("#conversation-status"),
  transcript: document.querySelector("#transcript"),
  changeHistoryList: document.querySelector("#change-history-list"),
  changeHistoryPending: document.querySelector("#change-history-pending"),
  changeHistoryInspection: document.querySelector("#change-history-inspection"),
  changeHistoryGroup: document.querySelector("#change-history-group"),
  changeProposalList: document.querySelector("#change-proposal-list"),
  changeReview: document.querySelector("#change-review"),
  changeReviewToggle: document.querySelector("#change-review-toggle"),
  changeReviewBody: document.querySelector("#change-review-body"),
  changeReviewSummary: document.querySelector("#change-review-summary"),
  changeReviewToggleLabel: document.querySelector("#change-review-toggle-label"),
  changeReviewActions: document.querySelector("#change-review-actions"),
  changeReviewStatus: document.querySelector("#change-review-status"),
  emptyState: document.querySelector("#empty-transcript"),
  errorBanner: document.querySelector("#error-banner"),
  explorerStatus: document.querySelector("#explorer-status"),
  filePreview: document.querySelector("#file-preview-content"),
  fileTree: document.querySelector("#file-tree"),
  historyList: document.querySelector("#history-list"),
  messageInput: document.querySelector("#message-input"),
  modelSelect: document.querySelector("#model-select"),
  newConversation: document.querySelector("#new-conversation"),
  modelDetails: document.querySelector("#model-details"),
  modelSearch: document.querySelector("#model-search"),
  providerSelect: document.querySelector("#provider-select"),
  previewMeta: document.querySelector("#preview-meta"),
  previewTitle: document.querySelector("#preview-title"),
  projectForm: document.querySelector("#project-form"),
  projectIndicator: document.querySelector("#status-project"),
  projectMessage: document.querySelector("#project-message"),
  projectName: document.querySelector("#project-name"),
  projectPath: document.querySelector("#project-path"),
  projectPathInput: document.querySelector("#project-path-input"),
  projectSubmit: document.querySelector("#project-submit"),
  projectCancel: document.querySelector("#project-cancel"),
  refreshHistory: document.querySelector("#refresh-history"),
  refreshCatalogue: document.querySelector("#refresh-catalogue"),
  refreshChangeHistory: document.querySelector("#refresh-change-history"),
  refreshTree: document.querySelector("#refresh-tree"),
  requestDuration: document.querySelector("#request-duration"),
  searchCase: document.querySelector("#search-case"),
  searchExtensions: document.querySelector("#search-extensions"),
  searchForm: document.querySelector("#search-form"),
  searchQuery: document.querySelector("#search-query"),
  searchResults: document.querySelector("#search-results"),
  searchScope: document.querySelector("#search-scope"),
  sendButton: document.querySelector("#send-button"),
  sidebarToggle: document.querySelector("#sidebar-toggle"),
  shellSidebar: document.querySelector("#shell-sidebar"),
  stopButton: document.querySelector("#stop-button"),
  statusBar: document.querySelector("#status-strip"),
  statusDotBackend: document.querySelector("#status-dot-backend"),
  statusBackend: document.querySelector("#status-backend"),
  statusDotAuth: document.querySelector("#status-dot-auth"),
  statusAuth: document.querySelector("#status-auth"),
  statusDotProject: document.querySelector("#status-dot-project"),
  statusProject: document.querySelector("#status-project"),
  statusModel: document.querySelector("#status-model"),
  statusTokens: document.querySelector("#status-tokens"),
  tokenUsage: document.querySelector("#token-usage"),
  sessionTitle: document.querySelector("#session-title"),
  themeToggle: document.querySelector("#theme-toggle"),
  historyToggle: document.querySelector("#history-toggle"),
  modelPopover: document.querySelector("#model-popover"),
};

function setStatusDot(dotElement, labelElement, connected) {
  if (dotElement) {
    dotElement.className = `status-dot${connected ? " connected" : ""}`;
  }
  if (labelElement) {
    labelElement.textContent = connected ? (labelElement.dataset.connected || "") : labelElement.textContent;
  }
}

function applyTheme(theme) {
  const html = document.documentElement;
  if (theme === "system") {
    html.removeAttribute("data-theme");
  } else {
    html.setAttribute("data-theme", theme);
  }
}

function updateThemeToggle() {
  if (!elements.themeToggle) return;
  elements.themeToggle.textContent = THEME_LABELS[state.theme] || "System";
  elements.themeToggle.title = `Theme: ${THEME_LABELS[state.theme] || "System"} (click to change)`;
}

function toggleTheme() {
  const current = state.theme || "system";
  state.theme = nextTheme(current, THEME_CYCLE);
  applyTheme(state.theme);
  writeTheme(state.theme);
  updateThemeToggle();
}

function showError(message) {
  elements.errorBanner.textContent = message;
  elements.errorBanner.classList.remove("is-notice");
  elements.errorBanner.hidden = false;
}

function showNotice(message) {
  elements.errorBanner.textContent = message;
  elements.errorBanner.classList.add("is-notice");
  elements.errorBanner.hidden = false;
}

function clearError() {
  elements.errorBanner.textContent = "";
  elements.errorBanner.classList.remove("is-notice");
  elements.errorBanner.hidden = true;
}

function reportBulkResult(label, attempted, failures, verb, perOperation = false) {
  const noun = perOperation ? "operations" : "proposals";
  const succeeded = attempted - failures.length;
  const summary = `${succeeded} of ${attempted} ${noun} ${verb}`;
  if (failures.length === 0) {
    if (attempted > 0) showNotice(`${label}: ${summary}.`);
    return;
  }
  const detail = failures.slice(0, 3)
    .map((failure) => (failure.path ? `${failure.path}: ${failure.message}` : failure.message))
    .join(" ");
  const extra = failures.length > 3 ? ` (+${failures.length - 3} more)` : "";
  showError(`${label}: ${summary}; ${failures.length} failed. ${detail}${extra}`);
}

function toggleSidebar() {
  state.sidebarCollapsed = !state.sidebarCollapsed;
  if (elements.shellSidebar) {
    elements.shellSidebar.classList.toggle("collapsed", state.sidebarCollapsed);
  }
  if (elements.sidebarToggle) {
    elements.sidebarToggle.setAttribute("aria-expanded", String(!state.sidebarCollapsed));
  }
}

function updateControls() {
  const signedIn = Boolean(window.puter?.auth?.isSignedIn?.());
  const busy = state.controller !== null;
  elements.chatForm.classList.toggle("busy", busy);
  const hasProject = Boolean(state.project?.available);
  const hasSelectedModel = Boolean(elements.modelSelect.value);
  elements.messageInput.placeholder = !signedIn
    ? "Sign in with Puter to start…"
    : !hasProject
      ? "Open a project folder first…"
      : "Ask anything about your code…";
  elements.authButton.classList.toggle("primary", !signedIn);

  elements.authButton.disabled = !window.puter?.auth || busy;
  elements.authButton.textContent = signedIn ? "Signed in" : "Sign in";
  elements.messageInput.disabled = !signedIn || !hasProject || busy || state.catalogueLoading || !hasSelectedModel;
  elements.newConversation.disabled = busy || !hasProject || !hasSelectedModel;
  elements.modelSelect.disabled = busy || state.catalogueLoading || elements.modelSelect.options.length === 0;
  elements.providerSelect.disabled = busy || state.providers.length === 0 || state.catalogueLoading;
  elements.modelSearch.disabled = state.models.length === 0 || state.catalogueLoading;
  elements.refreshCatalogue.disabled = state.catalogueLoading;
  elements.sendButton.disabled = !signedIn || !hasProject || busy || state.catalogueLoading || !hasSelectedModel;
  elements.stopButton.disabled = !busy;
  for (const action of elements.conversationList.querySelectorAll("button")) {
    action.disabled = busy;
  }

  elements.projectPathInput.disabled = busy;
  elements.browseProject.disabled = busy;
  elements.projectSubmit.disabled = busy;
  elements.refreshTree.disabled = !hasProject || busy;
  for (const element of [
    elements.searchQuery,
    elements.searchScope,
    elements.searchCase,
    elements.searchExtensions,
    elements.searchForm.querySelector("button[type='submit']"),
  ]) {
    element.disabled = !hasProject || busy;
  }

  updateStatusStrip();
}

function updateStatusStrip() {
  const project = state.project;
  const model = elements.modelSelect.value || state.conversation?.model_id;
  const provider = elements.providerSelect.value || state.conversation?.provider_id;
  const signedIn = Boolean(window.puter?.auth?.isSignedIn?.());
  const busy = state.controller !== null;

  if (elements.statusDotBackend && elements.statusBackend) {
    const ok = Boolean(window.puter); // backend reachable is assumed if app loaded
    elements.statusDotBackend.className = `status-dot${ok ? " connected" : ""}`;
    elements.statusBackend.textContent = ok ? "Backend" : "Backend";
  }
  if (elements.statusDotAuth && elements.statusAuth) {
    elements.statusDotAuth.className = `status-dot${signedIn ? " connected" : ""}`;
    elements.statusAuth.textContent = signedIn ? "Puter" : "Puter";
  }
  if (elements.statusDotProject && elements.statusProject) {
    const connected = project?.available;
    elements.statusDotProject.className = `status-dot${connected ? " connected" : ""}`;
    elements.statusProject.textContent = connected ? (project ? project.name : "Project") : "No project";
  }
  if (elements.statusModel) {
    elements.statusModel.textContent = model ? `${provider ? `${provider} · ` : ""}${model}` : "No model";
  }
  if (elements.statusTokens) {
    elements.statusTokens.textContent = elements.tokenUsage.textContent || "—";
  }
  if (elements.sessionTitle) {
    elements.sessionTitle.textContent = state.conversation?.title || "No session";
  }
}

function projectApiError(response, data) {
  if (typeof data?.detail === "string") return data.detail;
  return `Local project request failed (HTTP ${response.status}).`;
}

async function jsonRequest(url, options = {}) {
  const response = await fetch(url, options);
  let data;
  try {
    data = await response.json();
  } catch {
    throw new Error(`Local project request returned an invalid response (HTTP ${response.status}).`);
  }
  if (!response.ok) throw new Error(projectApiError(response, data));
  return data;
}

function isNearBottom(el, threshold = 48) {
  return el.scrollHeight - el.scrollTop - el.clientHeight < threshold;
}
function scrollIfAtBottom() {
  if (isNearBottom(elements.transcript)) {
    elements.transcript.scrollTop = elements.transcript.scrollHeight;
  }
}

function renderMessage(role, text) {
  elements.emptyState.hidden = true;
  const message = document.createElement("article");
  message.className = `message message-${role}`;
  let copyButton = null;
  if (role === "assistant") {
    const label = document.createElement("span");
    label.className = "message-label";
    label.textContent = "Assistant";
    message.append(label);
    copyButton = document.createElement("button");
    copyButton.className = "button ghost compact";
    copyButton.type = "button";
    copyButton.textContent = "Copy";
    copyButton.setAttribute("aria-label", "Copy assistant response");
    copyButton.disabled = !text;
    copyButton.addEventListener("click", async () => {
      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error("Clipboard access is unavailable in this browser.");
        }
        const content = message.querySelector(".message-content");
        await navigator.clipboard.writeText(content ? content.textContent : "");
        copyButton.textContent = "Copied";
        window.setTimeout(() => {
          copyButton.textContent = "Copy";
        }, 1500);
      } catch {
        copyButton.textContent = "Failed";
        copyButton.title = "Clipboard access failed. Select and copy the response manually.";
      }
    });
  }
  const content = document.createElement("span");
  content.className = "message-content";
  content.textContent = text;
  if (copyButton) message.append(copyButton);
  message.append(content);
  elements.transcript.append(message);
  scrollIfAtBottom();
  return content;
}

function resetConversation() {
  state.messages = [];
  state.toolActivities.clear();
  currentToolGroup = null;
  elements.transcript.replaceChildren(elements.emptyState);
  elements.emptyState.hidden = false;
  elements.requestDuration.textContent = "Ready";
  elements.tokenUsage.textContent = "";
  updateStatusStrip();
}

function setConversationStatus(status) {
  elements.conversationStatus.className = "conversation-status";
  if (!status || status === "idle") {
    elements.conversationStatus.hidden = true;
    elements.conversationStatus.textContent = "";
    return;
  }
  elements.conversationStatus.hidden = false;
  if (status === "interrupted") {
    elements.conversationStatus.classList.add("conversation-status-interrupted");
    elements.conversationStatus.textContent =
      "The last request stopped before it finished. Your messages are saved. Send another message to continue.";
  } else {
    elements.conversationStatus.textContent = "Working…";
  }
}

function updateConversationHeading() {
  elements.conversationHeading.textContent = state.conversation?.title || "Conversation";
  updateStatusStrip();
}

function relativeConversationTime(timestamp) {
  const date = new Date(timestamp);
  if (Number.isNaN(date.getTime())) return "";
  const s = (Date.now() - date.getTime()) / 1000;
  if (s < 60) return "now";
  if (s < 3600) return `${Math.floor(s / 60)}m`;
  if (s < 86400) return `${Math.floor(s / 3600)}h`;
  return `${Math.floor(s / 86400)}d`;
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function renderEmptyState({ icon = "○", heading, text, action = null, containerClass = "empty-state", listClass = null }) {
  const wrapper = document.createElement("div");
  wrapper.className = containerClass;
  if (listClass) wrapper.className = listClass;
  const iconEl = document.createElement("div");
  iconEl.className = "empty-state-icon";
  iconEl.setAttribute("aria-hidden", "true");
  iconEl.textContent = icon;
  const headingEl = document.createElement("h4");
  headingEl.className = "empty-state-heading";
  headingEl.textContent = heading;
  const textEl = document.createElement("p");
  textEl.className = "empty-state-text";
  textEl.textContent = text;
  wrapper.append(iconEl, headingEl, textEl);
  if (action) wrapper.append(action);
  return wrapper;
}

function setProject(project) {
  state.project = project;
  if (!project) {
    elements.projectName.textContent = "No project";
    elements.projectPath.textContent = "Choose a local directory to enable project tools.";
    elements.projectPathInput.value = "";
    elements.fileTree.replaceChildren();
    elements.searchResults.replaceChildren();
    elements.previewTitle.textContent = "No file selected";
    elements.previewMeta.textContent = "";
    elements.filePreview.textContent = "Choose a text file to preview it.";
    elements.explorerStatus.textContent = "Select a project to browse its files.";
  } else {
    elements.projectName.textContent = project.name;
    elements.projectPath.textContent = project.path;
    elements.projectPathInput.value = project.path;
    if (!project.available) {
      elements.explorerStatus.textContent = "This directory is no longer available. Select it again to continue.";
    }
  }
  elements.projectForm.hidden = Boolean(project);
  updateControls();
}

async function loadProject() {
  const data = await jsonRequest("/api/project");
  setProject(data.project);
  if (state.project?.available) await loadTree();
}

async function selectProject(path) {
  elements.projectMessage.textContent = "Validating directory…";
  try {
    const data = await jsonRequest("/api/project", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({ path }),
    });
    setProject(data.project);
    state.conversation = null;
    state.conversationId = null;
    resetChangeReviewContext();
    resetConversation();
    updateConversationHeading();
    setConversationStatus(null);
    elements.searchResults.replaceChildren();
    elements.projectMessage.textContent = "Project opened. File changes require your approval.";
    await loadTree();
    await loadConversations();
    await loadChangeReview({ full: true });
    await loadChangeInbox();
  } catch (error) {
    elements.projectMessage.textContent = error.message;
  }
}

async function browseProject() {
  elements.projectMessage.textContent = "Choose a project directory in the system dialog…";
  elements.browseProject.disabled = true;
  try {
    const data = await jsonRequest("/api/project/pick", { method: "POST" });
    if (data.cancelled) {
      elements.projectMessage.textContent = "Folder selection cancelled.";
      return;
    }
    elements.projectPathInput.value = data.path;
    await selectProject(data.path);
  } catch (error) {
    elements.projectMessage.textContent = error.message;
  } finally {
    elements.browseProject.disabled = false;
    updateControls();
  }
}

function createTreeEntry(entry, depth = 0) {
  const item = document.createElement("li");
  item.className = `tree-entry${entry.kind === "directory" ? " tree-directory" : " tree-file"}`;
  const button = document.createElement("button");
  button.type = "button";
  button.className = "tree-button";
  button.title = entry.path;
  button.setAttribute("role", "treeitem");
  button.setAttribute("aria-level", String(depth + 1));

  const label = document.createElement("span");
  label.className = "tree-label";
  label.textContent = `${entry.kind === "directory" ? "" : ""}${entry.name}`;
  button.append(label);
  const size = document.createElement("span");
  size.className = "tree-size";
  size.textContent = entry.kind === "file" ? formatBytes(entry.size_bytes) : "";
  button.append(size);
  item.append(button);

  if (entry.kind === "directory") {
    button.setAttribute("aria-expanded", "false");
    button.addEventListener("click", async () => {
      const expanded = button.getAttribute("aria-expanded") === "true";
      if (expanded) {
        item.querySelector(":scope > .tree-children")?.remove();
        button.setAttribute("aria-expanded", "false");
        return;
      }
      button.setAttribute("aria-expanded", "true");
      const children = document.createElement("ul");
      children.className = "tree-children";
      children.setAttribute("role", "group");
      item.append(children);
      try {
        await populateTree(entry.path, children, depth + 1);
      } catch (error) {
        button.setAttribute("aria-expanded", "false");
        children.remove();
        elements.explorerStatus.textContent = error.message;
      }
    });
  } else {
    button.addEventListener("click", () => previewFile(entry.path));
  }
  return item;
}

async function populateTree(path, container, depth = 0) {
  const query = new URLSearchParams({ path });
  const data = await jsonRequest(`/api/project/tree?${query}`);
  for (const entry of data.entries) container.append(createTreeEntry(entry, depth));
  if (data.truncated) {
    const more = document.createElement("li");
    more.textContent = "Directory listing truncated.";
    container.append(more);
  }
  return data.entries.length;
}

async function loadTree() {
  if (!state.project?.available) return;
  elements.fileTree.replaceChildren();
  elements.explorerStatus.textContent = "Loading project files…";
  const root = document.createElement("ul");
  root.className = "tree-list";
  root.setAttribute("role", "tree");
  elements.fileTree.append(root);
  const count = await populateTree("", root);
  elements.explorerStatus.textContent = count
    ? `${count} top-level entries. Excluded files and symbolic links are hidden.`
    : "";
  if (count === 0) {
    root.replaceChildren();
    const empty = renderEmptyState({
      icon: "▤",
      heading: "Empty project",
      text: "This project directory has no files yet. Add files and refresh the tree to see them here.",
    });
    elements.fileTree.replaceChildren(empty);
  } else {
    elements.fileTree.replaceChildren(root);
  }
}

async function previewFile(path) {
  elements.previewTitle.textContent = path;
  elements.previewMeta.textContent = "Loading…";
  elements.filePreview.textContent = "";
  try {
    const query = new URLSearchParams({ path });
    const data = await jsonRequest(`/api/project/file?${query}`);
    const lines = data.content.split(/\r?\n/);
    elements.filePreview.textContent = lines
      .map((line, index) => `${data.line_start + index}  ${line}`)
      .join("\n");
    elements.previewMeta.textContent = "";
  } catch (error) {
    elements.filePreview.textContent = error.message;
    elements.previewMeta.textContent = "Unavailable";
  }
}

function renderSearchResults(data) {
  elements.searchResults.replaceChildren();
  if (data.matches.length === 0) {
    const empty = renderEmptyState({
      icon: "⌕",
      heading: "No matches found",
      text: "Nothing matched your search. Try a different term or search in all files.",
      listClass: "search-results",
    });
    elements.searchResults.append(empty);
    return;
  }
  for (const match of data.matches) {
    const item = document.createElement("li");
    const button = document.createElement("button");
    button.type = "button";
    button.className = "search-result";
    const location = document.createElement("span");
    location.className = "search-result-path";
    location.textContent = `${match.path}${match.line ? `:${match.line}` : ""}`;
    button.append(location);
    if (match.snippet) {
      const snippet = document.createElement("span");
      snippet.textContent = match.snippet;
      button.append(snippet);
    }
    button.addEventListener("click", () => previewFile(match.path));
    item.append(button);
    elements.searchResults.append(item);
  }
  if (data.truncated) {
    const note = document.createElement("li");
    note.textContent = `Showing the first ${data.matches.length} matches; results were truncated.`;
    elements.searchResults.append(note);
  }
}

async function searchProject(event) {
  event.preventDefault();
  clearError();
  const query = elements.searchQuery.value.trim();
  if (!query || !state.project?.available) return;
  elements.searchResults.replaceChildren();
  const searching = document.createElement("li");
  searching.textContent = `Searching project for "${query}"…`;
  elements.searchResults.append(searching);
  const extensions = elements.searchExtensions.value
    .split(",")
    .map((extension) => extension.trim())
    .filter(Boolean);
  try {
    const data = await jsonRequest("/api/project/search", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      body: JSON.stringify({
        query,
        search_in: elements.searchScope.value,
        case_sensitive: elements.searchCase.checked,
        extensions,
      }),
    });
    renderSearchResults(data);
  } catch (error) {
    searching.textContent = error.message;
  }
}

function toolActivityLabel(activity) {
  const args = activity.arguments || {};
  if (activity.name === "read_file") return `Read file: ${args.path || "(missing path)"}`;
  if (activity.name === "get_file_info") return `Inspect file: ${args.path || "(missing path)"}`;
  if (activity.name === "list_directory") return `List directory: ${args.path || "project root"}`;
  if (activity.name === "search_files") return `Search for "${args.query || ""}" (${args.search_in || "both"})`;
  if (activity.name === "get_project_structure") return "Inspect project structure";
  return `Requested tool: ${activity.name}`;
}

function createTextStreamer(contentEl) {
  let buffer = "";
  let scheduled = false;
  function flush() {
    scheduled = false;
    contentEl.textContent = buffer;
    const copyButton = contentEl.closest(".message")?.querySelector(".button");
    if (copyButton) copyButton.disabled = !buffer;
    scrollIfAtBottom();
  }
  return {
    push(chunk) {
      buffer += chunk;
      if (!scheduled) {
        scheduled = true;
        requestAnimationFrame(flush);
      }
    },
    value: () => buffer,
  };
}

function ensureToolGroup() {
  document.querySelector(".status-line-thinking")?.remove();
  if (!currentToolGroup) {
    currentToolGroup = document.createElement("details");
    currentToolGroup.className = "tool-group";
    currentToolGroup.dataset.total = "0";
    currentToolGroup.dataset.complete = "0";
    const summary = document.createElement("summary");
    summary.innerHTML = `<span class="status-dot-pulse"></span><span class="tool-group-label">Working…</span>`;
    currentToolGroup.append(summary);
    elements.transcript.append(currentToolGroup);
  }
  return currentToolGroup;
}

function updateToolGroupLabel() {
  if (!currentToolGroup) return;
  const total = Number(currentToolGroup.dataset.total || "0");
  const complete = Number(currentToolGroup.dataset.complete || "0");
  const dot = currentToolGroup.querySelector(".status-dot-pulse, .status-dot-static");
  const label = currentToolGroup.querySelector(".tool-group-label");
  if (complete >= total && total > 0) {
    if (dot) dot.className = "status-dot-static";
    if (label) label.textContent = `${complete} step${complete === 1 ? "" : "s"} done`;
  } else if (label) {
    label.textContent = `Working… ${complete}/${total}`;
  }
}

function updateToolActivity(activity) {
  let entry = state.toolActivities.get(activity.id);
  if (!entry) {
    entry = document.createElement("div");
    entry.className = "tool-row";
    const kind = document.createElement("span");
    kind.className = "tool-kind";
    kind.textContent = TOOL_LABELS[activity.name] || activity.name;
    const path = document.createElement("span");
    path.className = "tool-path";
    path.textContent = "";
    const status = document.createElement("span");
    status.className = "tool-status";
    entry.append(kind, path, status);
    state.toolActivities.set(activity.id, entry);
    const group = ensureToolGroup();
    group.append(entry);
    group.dataset.total = String(Number(group.dataset.total || "0") + 1);
  }
  const pathEl = entry.querySelector(".tool-path");
  const statusEl = entry.querySelector(".tool-status");
  const args = activity.arguments || {};
  if (activity.name === "read_file" || activity.name === "edit_file" || activity.name === "create_file" || activity.name === "apply_patch" || activity.name === "delete_file" || activity.name === "get_file_info") {
    pathEl.textContent = args.path || "";
  } else if (activity.name === "list_directory") {
    pathEl.textContent = args.path || "project root";
  } else if (activity.name === "search_files") {
    pathEl.textContent = `${args.query || ""} (${args.search_in || "both"})`;
  } else {
    pathEl.textContent = "";
  }
  if (activity.status === "running") {
    entry.className = "tool-row running";
    statusEl.textContent = "Running…";
  } else {
    const wasTerminal = entry.classList.contains("complete") || entry.classList.contains("error");
    entry.classList.remove("running");
    entry.classList.toggle("complete", activity.status === "complete");
    entry.classList.toggle("error", activity.status === "error");
    if (activity.status === "error") {
      statusEl.textContent = `Error: ${activity.result?.error || "Tool failed"}`;
    } else {
      statusEl.textContent = "Done";
    }
    if (!wasTerminal && (activity.status === "complete" || activity.status === "error")) {
      const group = currentToolGroup;
      if (group) {
        group.dataset.complete = String(Number(group.dataset.complete || "0") + 1);
        updateToolGroupLabel();
      }
    }
  }
  if (state.controller) {
    if (activity.status === "running") {
      if (REVIEW_TOOLS.has(activity.name)) {
        setActivity("Waiting for your review — approve or reject the changes below", { waiting: true });
      } else {
        const label = TOOL_LABELS[activity.name] || activity.name;
        setActivity(`${label} ${pathEl.textContent}…`.replace(/\s+/g, " "));
      }
    } else {
      setActivity("Thinking…");
    }
  }
  scrollIfAtBottom();
}

function renderDiffInto(pre, text) {
  pre.replaceChildren();
  for (const line of text.split("\n")) {
    const span = document.createElement("span");
    span.className =
      line.startsWith("+++") || line.startsWith("---") ? "diff-meta" :
      line.startsWith("@@") ? "diff-hunk" :
      line.startsWith("+") ? "diff-add" :
      line.startsWith("-") ? "diff-del" : "";
    span.textContent = line || " ";
    pre.append(span);
  }
}

function friendlyValidation(message) {
  if (/protected/i.test(message)) {
    return "Kinu isn't allowed to change this file. Reject it and ask for another approach.";
  }
  if (/stale|changed on disk|hash/i.test(message)) {
    return "This file changed after Kinu read it. Reject this and ask Kinu to try again.";
  }
  return message;
}

function operationRank(operation) {
  const isPending = (operation.status === "proposed" || operation.status === "approved") && !operation.validation_error;
  return isPending ? 0 : 1;
}

function proposalTotals(operations) {
  let added = 0;
  let removed = 0;
  for (const operation of operations) {
    added += Number(operation.added_lines) || 0;
    removed += Number(operation.removed_lines) || 0;
  }
  return { added, removed };
}

function renderChangeProposal(proposalData) {
  const { proposal, operations } = proposalData;
  const group = document.createElement("details");
  group.className = "change-proposal-group";
  const isPending = operations.some(
    (operation) => (operation.status === "proposed" || operation.status === "approved") && !operation.validation_error,
  );
  group.open = state.expandedProposals.has(proposal.id) || isPending;
  if (group.open) state.expandedProposals.add(proposal.id);
  else state.expandedProposals.delete(proposal.id);

  const summary = document.createElement("summary");
  summary.className = "change-proposal-summary";
  const title = document.createElement("span");
  title.className = "change-proposal-title";
  title.textContent = proposal.title || "Proposed changes";
  const counts = proposalTotals(operations);
  const meta = document.createElement("span");
  meta.className = "change-proposal-meta";
  meta.textContent = `${operations.length} file${operations.length === 1 ? "" : "s"} · +${counts.added} −${counts.removed}`;
  const status = document.createElement("span");
  status.className = `change-status change-status-${proposal.status}`;
  status.textContent = proposal.status;
  summary.append(title, meta, status);
  group.append(summary);

  for (const operation of [...operations].sort((a, b) => operationRank(a) - operationRank(b))) {
    group.append(renderChangeOperation(proposal, operation, operations));
  }
  return group;
}

function renderChangeOperation(proposal, operation, operations) {
  const row = document.createElement("div");
  row.className = "change-operation";
  const isPending = operation.status === "proposed" || operation.status === "approved";
  if (!isPending) row.classList.add("change-operation-done");
  if (operation.validation_error) row.classList.add("change-operation-blocked");

  const line = document.createElement("div");
  line.className = "change-operation-line";

  const path = document.createElement("span");
  path.className = "change-operation-path";
  path.textContent = operation.path || operation.absolute_path;
  path.title = operation.absolute_path || operation.path;

  const kind = document.createElement("span");
  kind.className = "change-operation-kind";
  kind.textContent = operation.operation.replaceAll("_", " ");

  const counts = document.createElement("span");
  counts.className = "change-operation-counts";
  counts.textContent = `+${operation.added_lines} −${operation.removed_lines}`;

  const status = document.createElement("span");
  status.className = `change-status change-status-${operation.status}`;
  status.textContent = operation.status;

  line.append(path, kind, counts, status);

  const details = document.createElement("details");
  details.className = "change-operation-details";
  const diffKey = `${proposal.id}:${operation.id}`;
  details.open = state.expandedDiffs.has(diffKey);
  details.addEventListener("toggle", () => {
    if (details.open) state.expandedDiffs.add(diffKey);
    else state.expandedDiffs.delete(diffKey);
  });

  if (operation.validation_error) {
    const validation = document.createElement("div");
    validation.className = "change-validation-error";
    validation.textContent = friendlyValidation(operation.validation_error);
    details.append(validation);
  } else if (operation.diff) {
    const diffWrap = document.createElement("details");
    diffWrap.className = "change-diff-wrap";
    const diffSummary = document.createElement("summary");
    diffSummary.textContent = "View diff";
    const diff = document.createElement("pre");
    diff.className = "change-diff";
    renderDiffInto(diff, operation.diff);
    diffWrap.append(diffSummary, diff);
    details.append(diffWrap);
  }
  if (operation.operation === "delete_file" && !operation.validation_error) {
    const deletionSummary = document.createElement("div");
    deletionSummary.className = "change-delete-summary";
    deletionSummary.textContent = "This operation permanently removes this file unless it is undone.";
    details.append(deletionSummary);
  }
  if (operation.error) {
    const error = document.createElement("div");
    error.className = "change-validation-error";
    error.textContent = operation.error;
    details.append(error);
  }

  const actions = document.createElement("div");
  actions.className = "change-operation-actions";
  const actionKey = `${proposal.id}:${operation.id}`;
  const actionPending = state.pendingChangeActions.has(actionKey) || state.pendingChangeActions.has("all");
  const proposalData = { proposal, operations };
  if (isPending && !operation.validation_error) {
    const approve = document.createElement("button");
    approve.className = "button primary compact";
    approve.type = "button";
    approve.textContent = operation.status === "approved" ? "Retry apply" : operation.operation === "delete_file" ? "Approve deletion" : "Approve";
    approve.disabled = actionPending;
    approve.addEventListener("click", () => runChangeAction(proposal.id, operation.id, "approve", proposalData));
    actions.append(approve);
    const reject = document.createElement("button");
    reject.className = "button secondary compact";
    reject.type = "button";
    reject.textContent = "Reject";
    reject.disabled = actionPending;
    reject.addEventListener("click", () => runChangeAction(proposal.id, operation.id, "reject", proposalData));
    actions.append(reject);
  } else if (operation.status === "applied") {
    const undo = document.createElement("button");
    undo.className = "button secondary compact";
    undo.type = "button";
    undo.textContent = "Undo";
    undo.disabled = actionPending;
    undo.addEventListener("click", () => runChangeAction(proposal.id, operation.id, "undo", proposalData));
    actions.append(undo);
  }
  if (actionPending) {
    const applying = document.createElement("span");
    applying.className = "change-action-pending";
    applying.textContent = "Saving…";
    actions.append(applying);
  }
  if (actions.childElementCount) row.append(actions);

  row.append(line, details);
  return row;
}

function renderChangeReview() {
  elements.changeProposalList.replaceChildren();
  elements.changeReviewActions.replaceChildren();
  const hasActive = Boolean(state.conversationId);
  const entries = [...state.changeProposals.values()];
  const isApprovable = (proposal) => (proposal.operations || []).length > 0
    && (proposal.operations || []).every((operation) => operation.status === "proposed" && !operation.validation_error);
  let anyApprovable = false;
  let fileCount = 0;
  let totalAdded = 0;
  let totalRemoved = 0;
  for (const proposal of entries) {
    if (isApprovable(proposal)) anyApprovable = true;
    for (const operation of proposal.operations || []) {
      fileCount += 1;
      totalAdded += Number(operation.added_lines) || 0;
      totalRemoved += Number(operation.removed_lines) || 0;
    }
  }

  if (!hasActive) {
    elements.changeReview.hidden = true;
    elements.changeReviewStatus.textContent = "";
    elements.changeReviewSummary.textContent = "";
    elements.changeReviewToggleLabel.textContent = "";
    elements.changeReviewToggle.setAttribute("aria-expanded", "false");
    elements.changeReviewBody.hidden = true;
    return;
  }

  // Render proposals and actions into the body (hidden whenever the dock is collapsed).
  if (entries.length === 0) {
    const empty = document.createElement("li");
    empty.className = "session-empty";
    empty.textContent = "No changes to review in this conversation.";
    elements.changeProposalList.append(empty);
  } else {
    for (const proposal of entries) elements.changeProposalList.append(renderChangeProposal(proposal));
  }
  const anyPending = entries.some((proposal) => (proposal.operations || []).some(isPendingOperation));
  renderChangeReviewActions(anyPending, anyApprovable);

  const result = resolveDockVisibility(entries, state.changeReviewManual.get(state.conversationId) ?? null);
  if (result.record) state.changeReviewManual.set(state.conversationId, result.record);
  else state.changeReviewManual.delete(state.conversationId);
  state.changeReviewOpen = result.open;

  elements.changeReview.hidden = false;
  elements.changeReviewStatus.textContent = entries.length === 0
    ? "No changes"
    : anyPending ? "Awaiting your review" : "All handled";
  if (entries.length === 0) {
    elements.changeReviewSummary.textContent = "No changes";
  } else if (result.open) {
    elements.changeReviewSummary.textContent = `${fileCount} file${fileCount === 1 ? "" : "s"} changed · +${totalAdded} −${totalRemoved}`;
  } else {
    const count = result.pendingProposals > 0 ? result.pendingProposals : entries.length;
    elements.changeReviewSummary.textContent = `(${count})`;
  }
  elements.changeReviewToggleLabel.textContent = result.open ? "Hide" : "Show";
  elements.changeReviewToggle.setAttribute("aria-expanded", String(result.open));
  elements.changeReviewBody.hidden = !result.open;

  scrollIfAtBottom();
}

function renderChangeReviewActions(anyPending, anyApprovable) {
  elements.changeReviewActions.replaceChildren();
  if (!anyPending) return;
  const busy = state.pendingChangeActions.has("all");
  const rejectAll = document.createElement("button");
  rejectAll.className = "button secondary compact";
  rejectAll.type = "button";
  rejectAll.disabled = busy;
  rejectAll.textContent = "Reject all";
  rejectAll.addEventListener("click", () => rejectAllChanges());
  const approveAll = document.createElement("button");
  approveAll.className = "button primary compact";
  approveAll.type = "button";
  approveAll.disabled = !anyApprovable || busy;
  approveAll.textContent = "Approve all";
  approveAll.addEventListener("click", () => approveAllChanges());
  elements.changeReviewActions.append(rejectAll, approveAll);
}

async function approveAllChanges() {
  if (state.pendingChangeActions.has("all")) return;
  if (!window.confirm("Apply every validated operation in all proposals?")) return;
  const activeId = state.conversationId;
  state.pendingChangeActions.add("all");
  renderChangeReview();
  const attempted = [];
  const failures = [];
  try {
    for (const proposal of [...state.changeProposals.values()]) {
      const allProposed = proposal.operations.length > 0
        && proposal.operations.every((operation) => operation.status === "proposed" && !operation.validation_error);
      if (!allProposed) continue;
      attempted.push(proposal.proposal.id);
      try {
        const updated = await jsonRequest(`/api/change-proposals/${proposal.proposal.id}/approve`, { method: "POST" });
        showProposalDetails(updated);
      } catch (error) {
        failures.push({ id: proposal.proposal.id, message: error.message });
      }
    }
  } finally {
    state.pendingChangeActions.delete("all");
  }
  if (activeId && activeId !== state.conversationId) {
    await loadChangeReview({ full: true }).catch(() => {});
    await loadChangeInbox().catch(() => {});
  } else {
    await loadChangeReview({ full: false }).catch(() => {});
    await loadChangeInbox().catch(() => {});
  }
  renderChangeReview();
  reportBulkResult("Approve all", attempted.length, failures, "applied");
}

async function rejectAllChanges() {
  if (state.pendingChangeActions.has("all")) return;
  if (!window.confirm("Reject all proposed changes?")) return;
  const activeId = state.conversationId;
  state.pendingChangeActions.add("all");
  renderChangeReview();
  const attempted = [];
  const failures = [];
  try {
    for (const id of [...state.changeProposals.keys()]) {
      let fresh;
      try {
        fresh = await jsonRequest(`/api/change-proposals/${id}`);
      } catch (error) {
        failures.push({ id, path: "", message: error.message });
        continue;
      }
      showProposalDetails(fresh);
      for (const operation of fresh.operations) {
        if (operation.status !== "proposed") continue;
        attempted.push({ id, path: operation.path });
        try {
          const updated = await jsonRequest(`/api/change-proposals/${id}/operations/${operation.id}/reject`, { method: "POST" });
          showProposalDetails(updated);
        } catch (error) {
          failures.push({ id, path: operation.path, message: error.message });
        }
      }
    }
  } finally {
    state.pendingChangeActions.delete("all");
  }
  if (activeId && activeId !== state.conversationId) {
    await loadChangeReview({ full: true }).catch(() => {});
    await loadChangeInbox().catch(() => {});
  } else {
    await loadChangeReview({ full: false }).catch(() => {});
    await loadChangeInbox().catch(() => {});
  }
  renderChangeReview();
  reportBulkResult("Reject all", attempted.length, failures, "rejected", true);
}

function showInspection(details, conversationId) {
  const { proposal, operations } = details;
  const container = elements.changeHistoryInspection;
  container.replaceChildren();
  const title = document.createElement("p");
  title.className = "change-inspection-title";
  title.textContent = proposal.title;
  const conversation = state.conversations.find((candidate) => candidate.id === conversationId);
  const meta = document.createElement("p");
  meta.className = "change-inspection-meta";
  meta.textContent = `From: ${conversation?.title || "Another conversation"} · ${proposal.status} · ${operations.length} file${operations.length === 1 ? "" : "s"}`;
  const switchButton = document.createElement("button");
  switchButton.className = "button secondary compact";
  switchButton.type = "button";
  switchButton.textContent = `Open "${conversation?.title || "conversation"}" to review`;
  switchButton.addEventListener("click", () => openConversation(conversationId).catch((error) => showError(error.message)));
  const operationsList = document.createElement("div");
  operationsList.className = "change-inspection-operations";
  for (const operation of [...operations].sort((a, b) => operationRank(a) - operationRank(b))) {
    const row = document.createElement("div");
    row.className = "change-inspection-operation";
    const line = document.createElement("div");
    line.className = "change-inspection-operation-line";
    const path = document.createElement("span");
    path.className = "change-inspection-path";
    path.textContent = operation.path || operation.absolute_path;
    const kind = document.createElement("span");
    kind.className = "change-operation-kind";
    kind.textContent = operation.operation.replaceAll("_", " ");
    const counts = document.createElement("span");
    counts.className = "change-inspection-counts";
    counts.textContent = `+${operation.added_lines} −${operation.removed_lines}`;
    const status = document.createElement("span");
    status.className = `change-status change-status-${operation.status}`;
    status.textContent = operation.status;
    line.append(path, kind, counts, status);
    row.append(line);
    if (operation.diff && !operation.validation_error) {
      const diffWrap = document.createElement("details");
      diffWrap.className = "change-inspection-diff";
      const summary = document.createElement("summary");
      summary.textContent = "View diff";
      const diff = document.createElement("pre");
      diff.className = "change-diff";
      renderDiffInto(diff, operation.diff);
      diffWrap.append(summary, diff);
      row.append(diffWrap);
    }
    if (operation.validation_error) {
      const error = document.createElement("div");
      error.className = "change-validation-error";
      error.textContent = friendlyValidation(operation.validation_error);
      row.append(error);
    }
    operationsList.append(row);
  }
  container.append(title, meta, switchButton, operationsList);
  container.hidden = false;
  if (elements.changeHistoryGroup && elements.changeHistoryGroup.open === false) {
    elements.changeHistoryGroup.open = true;
  }
}

async function onHistoryEntryClick(proposal) {
  try {
    const details = await jsonRequest(`/api/change-proposals/${proposal.id}`);
    if (proposal.conversation_id !== state.conversationId) {
      showInspection(details, proposal.conversation_id);
    } else {
      elements.changeHistoryInspection.replaceChildren();
      elements.changeHistoryInspection.hidden = true;
      showProposalDetails(details);
    }
  } catch (error) {
    showError(`Could not load change history: ${error.message}`);
  }
}

function renderChangeHistory() {
  elements.changeHistoryInspection.replaceChildren();
  elements.changeHistoryInspection.hidden = true;
  const titles = new Map(state.conversations.map((conversation) => [conversation.id, conversation.title]));
  const summaries = sortInbox(state.proposalSummaries);
  const pending = summaries.filter(isPendingSummary).length;
  if (elements.changeHistoryPending) {
    elements.changeHistoryPending.textContent = pending > 0
      ? `${pending} pending review${pending === 1 ? "" : "s"}`
      : "";
    elements.changeHistoryPending.hidden = pending === 0;
  }
  elements.changeHistoryList.replaceChildren();
  if (summaries.length === 0) {
    const empty = document.createElement("li");
    empty.className = "session-empty";
    empty.textContent = "No proposed changes. Changes you approve will appear here.";
    elements.changeHistoryList.append(empty);
    return;
  }
  for (const proposal of summaries) {
    const item = document.createElement("li");
    item.className = "change-history-entry";
    if (isPendingSummary(proposal)) item.classList.add("is-pending");
    const isForeign = proposal.conversation_id !== state.conversationId;
    const button = document.createElement("button");
    button.type = "button";
    button.className = "change-history-entry-button";
    button.textContent = proposal.title;
    button.title = proposal.title;
    button.addEventListener("click", () => onHistoryEntryClick(proposal));
    const status = document.createElement("span");
    status.className = `change-status change-status-${proposal.status}`;
    status.textContent = proposal.status;
    const meta = document.createElement("span");
    meta.className = "change-history-conversation";
    meta.textContent = isForeign
      ? `From: ${titles.get(proposal.conversation_id) || "Another conversation"}`
      : (titles.get(proposal.conversation_id) || "Current conversation");
    item.append(button, status, meta);
    elements.changeHistoryList.append(item);
  }
}

function proposalToolResults(proposalData) {
  return new Map(proposalData.operations.map((operation) => {
    let result;
    if (operation.validation_error) {
      result = { ok: false, code: "invalid_proposal", error: `${operation.validation_error} The operation was not applied.` };
    } else if (operation.status === "applied") {
      result = { ok: true, status: "applied", operation: operation.operation, path: operation.path };
    } else if (operation.status === "rejected") {
      result = { ok: false, code: "rejected", error: "The local user rejected this proposed change; no file was modified." };
    } else if (operation.status === "rolled_back") {
      result = { ok: false, code: "rolled_back", error: "The proposed change was rolled back." };
    } else {
      result = { ok: false, code: "change_failed", error: operation.error || operation.validation_error || "The change was not applied." };
    }
    return [operation.tool_call_id, result];
  }));
}

function settleProposalWaiter(proposalData) {
  const proposalId = proposalData.proposal.id;
  const waiter = state.proposalWaiters.get(proposalId);
  if (!waiter) return;
  const terminalStatuses = new Set(["applied", "rejected", "failed", "rolled_back"]);
  if (!proposalData.operations.every((operation) => terminalStatuses.has(operation.status))) return;
  state.proposalWaiters.delete(proposalId);
  waiter.signal?.removeEventListener("abort", waiter.abortHandler);
  waiter.resolve(proposalToolResults(proposalData));
}

function proposalBelongsToActive(proposalData) {
  const conversationId = proposalData?.proposal?.conversation_id ?? proposalData?.conversation_id;
  return Boolean(state.conversationId) && conversationId === state.conversationId;
}

function resetChangeReviewContext() {
  state.changeProposals.clear();
  state.recentProposalIds.clear();
  state.activeConversationTotal = 0;
  state.activeConversationPending = 0;
  state.changeReviewOpen = false;
  state.contextRevision += 1;
}

function showProposalDetails(proposalData) {
  const belongsActive = proposalBelongsToActive(proposalData);
  if (belongsActive) {
    state.changeProposals.set(proposalData.proposal.id, proposalData);
    state.recentProposalIds.add(proposalData.proposal.id);
  }
  settleProposalWaiter(proposalData);
  if (belongsActive) renderChangeReview();
}

async function loadChangeInbox() {
  const revision = state.contextRevision;
  const data = await jsonRequest("/api/change-proposals");
  if (state.contextRevision !== revision) return;
  state.proposalSummaries = sortInbox(data.proposals);
  renderChangeHistory();
}

async function loadChangeReview({ full = true } = {}) {
  const conversationId = state.conversationId;
  const revision = state.contextRevision;
  if (!conversationId) {
    if (state.contextRevision === revision) {
      state.changeProposals.clear();
      state.recentProposalIds.clear();
      state.activeConversationTotal = 0;
      state.activeConversationPending = 0;
      renderChangeReview();
    }
    return;
  }
  if (full) state.recentProposalIds.clear();
  const data = await jsonRequest(`/api/change-proposals?conversation_id=${encodeURIComponent(conversationId)}`);
  if (state.contextRevision !== revision || state.conversationId !== conversationId) return;
  const summaries = data.proposals;
  const totals = summarizeProposals(summaries, conversationId);
  state.activeConversationTotal = totals.total;
  state.activeConversationPending = totals.pending;
  const ids = new Set(selectDockProposalIds(summaries, conversationId, state.recentProposalIds));
  const details = await Promise.all(
    [...ids].map((id) => jsonRequest(`/api/change-proposals/${id}`).catch(() => null)),
  );
  if (state.contextRevision !== revision || state.conversationId !== conversationId) return;
  state.changeProposals.clear();
  for (const detail of details) {
    if (!detail) continue;
    if (detail.proposal.conversation_id !== conversationId) continue;
    state.changeProposals.set(detail.proposal.id, detail);
  }
  renderChangeReview();
}

async function loadChangeHistory() {
  await loadChangeReview({ full: true });
  await loadChangeInbox();
}

async function afterProposalAction(actionProposalId, actionConversationId) {
  if (actionConversationId && actionConversationId !== state.conversationId) {
    await loadChangeReview({ full: true });
    await loadChangeInbox();
    return;
  }
  if (actionProposalId) state.recentProposalIds.add(actionProposalId);
  await loadChangeReview({ full: false });
  await loadChangeInbox();
}

async function runChangeAction(proposalId, operationId, action, proposalData) {
  const actionKey = operationId ? `${proposalId}:${operationId}` : `${proposalId}:all`;
  if (state.pendingChangeActions.has(actionKey)) return;
  const operation = proposalData.operations.find((candidate) => candidate.id === operationId);
  if (action === "approve" && operation?.operation === "delete_file") {
    if (!window.confirm(`Permanently delete ${operation.absolute_path || operation.path}?`)) return;
  }
  if (action === "approve-all" && !window.confirm("Apply every validated operation in this proposal?")) return;
  if (action === "undo" && !window.confirm(`Undo the applied change to ${operation?.absolute_path || operation?.path}?`)) return;

  state.pendingChangeActions.add(actionKey);
  renderChangeReview();
  try {
    const url = action === "approve-all"
      ? `/api/change-proposals/${proposalId}/approve`
      : `/api/change-proposals/${proposalId}/operations/${operationId}/${action}`;
    const updated = await jsonRequest(url, { method: "POST" });
    showProposalDetails(updated);
    await afterProposalAction(updated.proposal.id, updated.proposal.conversation_id);
  } catch (error) {
    await loadChangeReview({ full: true }).catch(() => {});
    await loadChangeInbox().catch(() => {});
    showError(`Could not ${action === "undo" ? "undo" : "apply"} the change: ${error.message}`);
  } finally {
    state.pendingChangeActions.delete(actionKey);
    renderChangeReview();
  }
}

async function proposeChangesFromModel({ calls, projectId, conversationId, signal }) {
  try {
    const data = await jsonRequest("/api/change-proposals", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        project_id: projectId,
        conversation_id: conversationId,
        operations: calls.map((call) => ({
          tool_call_id: call.id,
          name: call.name,
          arguments: call.input || {},
        })),
      }),
    });
    showProposalDetails(data);
    loadChangeInbox().catch((error) => showError(`Could not refresh change history: ${error.message}`));
    return await new Promise((resolve) => {
      const abortHandler = () => {
        state.proposalWaiters.delete(data.proposal.id);
        resolve(new Map(calls.map((call) => [
          call.id,
          {
            ok: false,
            code: "review_pending",
            error: "This request stopped, but the proposed changes are still saved and may already be approved. Check GET /api/change-proposals (or the Change History panel) for this proposal's current status before re-proposing the same files.",
          },
        ])));
      };
      state.proposalWaiters.set(data.proposal.id, { resolve, signal, abortHandler });
      signal?.addEventListener("abort", abortHandler, { once: true });
      if (signal?.aborted) abortHandler();
      else settleProposalWaiter(data);
    });
  } catch (error) {
    if (signal?.aborted) {
      return new Map(calls.map((call) => [
        call.id,
        { ok: false, code: "cancelled", error: "The request stopped before a proposal was created." },
      ]));
    }
    showError(`Could not create a change proposal: ${error.message}`);
    return new Map(calls.map((call) => [
      call.id,
      { ok: false, code: "proposal_failed", error: error.message },
    ]));
  }
}

function errorCodeFor(error) {
  if (error?.name === "AbortError") return "cancelled";
  const code = String(error?.code || error?.error || "").toLowerCase();
  if (code.includes("auth") || code.includes("sign_in") || code.includes("signed")) {
    return "authentication";
  }
  if (code.includes("network") || code.includes("timeout")) return "network";
  if (code && code !== "unknown") return "provider";
  return "unknown";
}

function errorMessageFor(error) {
  if (error?.name === "AbortError") return "Request stopped.";
  if (error?.code === "popup_blocked") {
    return "Puter sign-in was blocked. Allow pop-ups for this localhost page and try again.";
  }
  const message = typeof error?.message === "string" ? error.message.trim() : "";
  return message ? `Puter request failed: ${message}` : "Puter request failed. Check your connection and try again.";
}

function detailRow(label, value) {
  const term = document.createElement("dt");
  term.textContent = label;
  const description = document.createElement("dd");
  description.textContent = value;
  elements.modelDetails.append(term, description);
}

function renderModelDetails(model) {
  elements.modelDetails.replaceChildren();
  if (!model) return;
  detailRow("Identifier", modelIdentifier(model) || "Not provided");
  if (model.id && model.puterId && model.id !== model.puterId) detailRow("Model ID", model.id);
  detailRow("Context window", metadataValue(model.context));
  detailRow("Maximum output tokens", metadataValue(model.max_tokens));
  const pricing = [
    model.costs_currency,
    model.costs,
    model.input_cost_key && `Input key: ${model.input_cost_key}`,
    model.output_cost_key && `Output key: ${model.output_cost_key}`,
  ].filter((value) => value !== undefined && value !== null && value !== "");
  detailRow("Pricing", pricing.length ? pricing.map(metadataValue).join(" · ") : "Not provided");
  detailRow("Modalities", metadataValue(model.modalities));
  detailRow("Tool calling", toolCallingStatus(model.tool_call));
}

function showModelPopover(model) {
  if (!model || !elements.modelPopover) return;
  elements.modelPopover.replaceChildren();
  const title = document.createElement("p");
  title.className = "model-popover-title";
  title.textContent = modelLabel(model);
  elements.modelPopover.append(title);
  const provider = document.createElement("p");
  provider.className = "model-popover-provider";
  provider.textContent = model.provider || "Unknown provider";
  elements.modelPopover.append(provider);
  const grid = document.createElement("dl");
  grid.className = "model-popover-grid";
  for (const [label, value] of modelMetadataRows(model)) {
    const term = document.createElement("dt");
    term.textContent = label;
    const description = document.createElement("dd");
    description.textContent = value;
    grid.append(term, description);
  }
  elements.modelPopover.append(grid);
  if (elements.modelSelect && elements.modelSelect.value === modelIdentifier(model)) {
    const selected = document.createElement("p");
    selected.className = "model-popover-foot";
    selected.textContent = "This model is currently selected.";
    elements.modelPopover.append(selected);
  }
  elements.modelPopover.hidden = false;
  positionModelPopover();
}

function positionModelPopover() {
  if (!elements.modelPopover || elements.modelPopover.hidden) return;
  const select = elements.modelSelect;
  if (!select) return;
  const rect = select.getBoundingClientRect();
  const width = elements.modelPopover.offsetWidth;
  let left = rect.left;
  if (left + width > window.innerWidth - 8) left = window.innerWidth - width - 8;
  if (left < 8) left = 8;
  let top = rect.bottom + 6;
  if (top + elements.modelPopover.offsetHeight > window.innerHeight - 8) {
    top = rect.top - elements.modelPopover.offsetHeight - 6;
  }
  elements.modelPopover.style.left = `${Math.max(8, left)}px`;
  elements.modelPopover.style.top = `${Math.max(8, top)}px`;
}

function hideModelPopover() {
  if (elements.modelPopover) elements.modelPopover.hidden = true;
}

function renderModelOptions(preferredModel = "", persistSelection = false) {
  const visibleModels = filterModels(state.models, elements.providerSelect.value, elements.modelSearch.value)
    .filter((model) => modelIdentifier(model));
  elements.modelSelect.replaceChildren();
  for (const model of visibleModels) {
    const identifier = modelIdentifier(model);
    if (!identifier) continue;
    const option = document.createElement("option");
    option.value = identifier;
    option.textContent = modelLabel(model);
    elements.modelSelect.append(option);
  }
  const selected = visibleModels.find((model) => modelIdentifier(model) === preferredModel)
    || visibleModels[0]
    || null;
  let selectedIdentifier = selected ? modelIdentifier(selected) : "";
  if (selected) {
    elements.modelSelect.value = selectedIdentifier;
    renderModelDetails(selected);
  } else {
    renderModelDetails(null);
    hideModelPopover();
  }
  if (!selected && preferredModel) {
    const option = document.createElement("option");
    option.value = preferredModel;
    option.textContent = `${preferredModel} (not currently listed)`;
    elements.modelSelect.append(option);
    elements.modelSelect.value = preferredModel;
    selectedIdentifier = preferredModel;
  }
  if (persistSelection && selectedIdentifier) {
    state.savedSelection.provider = elements.providerSelect.value;
    state.savedSelection.model = selectedIdentifier;
    writeModelSelection(browserStorage, state.savedSelection.provider, state.savedSelection.model);
  }
  updateControls();
}

async function loadModels(
  provider,
  { refresh = false, preferredModel = "", persistSelection = true } = {},
) {
  if (!state.catalogue) return;
  state.catalogueLoading = true;
  elements.catalogueStatus.textContent = "Loading models…";
  updateControls();
  try {
    state.models = await state.catalogue.listModels(provider, { refresh });
    elements.catalogueStatus.textContent = "";
    renderModelOptions(
      preferredModel || state.savedSelection.model || "",
      persistSelection,
    );
    state.savedSelection.model = null;
  } catch (error) {
    state.models = [];
    elements.modelSelect.replaceChildren();
    renderModelDetails(null);
    elements.catalogueStatus.textContent = `Could not load models: ${error.message}`;
    updateControls();
  } finally {
    state.catalogueLoading = false;
    updateControls();
  }
}

async function loadProviders({
  refresh = false,
  preferredProvider = elements.providerSelect.value,
  preferredModel = state.savedSelection.model,
} = {}) {
  if (!window.puter?.ai) {
    elements.catalogueStatus.textContent = "Puter.js model discovery is unavailable.";
    return;
  }
  if (!state.catalogue) state.catalogue = createModelCatalogue({ ai: window.puter.ai });
  state.catalogueLoading = true;
  elements.catalogueStatus.textContent = "Loading providers…";
  updateControls();
  try {
    state.providers = await state.catalogue.listProviders({ refresh });
    elements.providerSelect.replaceChildren();
    for (const provider of state.providers) {
      const option = document.createElement("option");
      option.value = provider;
      option.textContent = provider;
      elements.providerSelect.append(option);
    }
    if (preferredProvider && !state.providers.includes(preferredProvider)) {
      state.providers.push(preferredProvider);
      const option = document.createElement("option");
      option.value = preferredProvider;
      option.textContent = `${preferredProvider} (not currently listed)`;
      elements.providerSelect.append(option);
    }
    if (state.providers.length === 0) {
      state.models = [];
      elements.modelSelect.replaceChildren();
      elements.catalogueStatus.textContent = "Puter returned no available providers.";
      renderModelDetails(null);
      return;
    }
    const selectedProvider = state.providers.includes(preferredProvider)
      ? preferredProvider
      : state.providers.includes(state.savedSelection.provider)
        ? state.savedSelection.provider
      : state.providers[0];
    elements.providerSelect.value = selectedProvider;
    await loadModels(selectedProvider, {
      refresh,
      preferredModel: preferredModel || "",
      persistSelection: !state.conversation,
    });
  } catch (error) {
    state.providers = [];
    state.models = [];
    elements.providerSelect.replaceChildren();
    elements.modelSelect.replaceChildren();
    renderModelDetails(null);
    elements.catalogueStatus.textContent = `Could not load providers: ${error.message}`;
  } finally {
    state.catalogueLoading = false;
    updateControls();
  }
}

async function refreshCatalogue() {
  const provider = state.conversation?.provider_id || elements.providerSelect.value || null;
  const model = state.conversation?.model_id || elements.modelSelect.value;
  if (!state.catalogue) {
    await loadProviders({ preferredProvider: provider, preferredModel: model });
    return;
  }
  await loadProviders({
    refresh: true,
    preferredProvider: provider,
    preferredModel: model,
  });
}

function renderConversationList() {
  elements.conversationList.replaceChildren();
  const visible = state.conversations.filter(
    (conversation) => conversation.title !== "New conversation" || conversation.id === state.conversationId,
  );
  if (visible.length === 0) {
    const empty = document.createElement("li");
    empty.className = "session-empty";
    empty.textContent = "No saved sessions. Create one above to start a new conversation.";
    elements.conversationList.append(empty);
    return;
  }
  for (const conversation of visible) {
    const item = document.createElement("li");
    item.className = `session-entry${conversation.id === state.conversationId ? " active" : ""}`;
    const title = document.createElement("button");
    title.type = "button";
    title.className = "session-entry-title";
    title.textContent = conversation.title;
    title.title = conversation.title;
    title.addEventListener("click", () => {
      openConversation(conversation.id).catch((error) => showError(error.message));
    });
    item.append(title);

    const time = document.createElement("time");
    time.className = "session-entry-meta";
    time.dateTime = conversation.last_activity_at;
    time.textContent = relativeConversationTime(conversation.last_activity_at);
    item.append(time);

    const actions = document.createElement("div");
    actions.className = "session-entry-actions";
    actions.style.display = "none";
    const rename = document.createElement("button");
    rename.type = "button";
    rename.textContent = "Rename";
    rename.addEventListener("click", (event) => {
      event.stopPropagation();
      const titleText = window.prompt("Rename session", conversation.title);
      if (titleText === null || !titleText.trim()) return;
      updateConversation(conversation.id, { title: titleText.trim() }).catch((error) => showError(error.message));
    });
    const remove = document.createElement("button");
    remove.type = "button";
    remove.textContent = "Delete";
    remove.addEventListener("click", (event) => {
      event.stopPropagation();
      if (window.confirm(`Delete “${conversation.title}” and its saved messages?`)) {
        deleteConversation(conversation.id).catch((error) => showError(error.message));
      }
    });
    actions.append(rename, remove);
    item.append(actions);

    item.addEventListener("mouseenter", () => { actions.style.display = "flex"; });
    item.addEventListener("mouseleave", () => { actions.style.display = "none"; });

    elements.conversationList.append(item);
  }
}

async function loadConversations() {
  const data = await jsonRequest("/api/conversations");
  state.conversations = data.conversations;
  renderConversationList();
  return data;
}

async function updateConversation(conversationId, update) {
  const data = await jsonRequest(`/api/conversations/${conversationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(update),
  });
  if (state.conversationId === conversationId) {
    state.conversation = data.conversation;
    updateConversationHeading();
  }
  await loadConversations();
}

async function deleteConversation(conversationId) {
  state.changeReviewManual.delete(conversationId);
  await jsonRequest(`/api/conversations/${conversationId}`, { method: "DELETE" });
  const deletedActive = state.conversationId === conversationId;
  if (deletedActive) {
    state.conversationId = null;
    state.conversation = null;
    resetChangeReviewContext();
    resetConversation();
    updateConversationHeading();
    setConversationStatus(null);
  }
  await loadConversations();
  await loadChangeInbox();
  if (state.conversationId) await loadChangeReview({ full: false });
  else await loadChangeReview({ full: true });
}

async function pruneEmptyConversations(keepId) {
  const candidates = state.conversations.filter(
    (conversation) => conversation.id !== keepId && conversation.title === "New conversation",
  );
  if (candidates.length === 0) return;
  const emptyIds = (
    await Promise.all(
      candidates.map(async (conversation) => {
        try {
          const data = await jsonRequest(`/api/conversations/${conversation.id}`);
          return Array.isArray(data.messages) && data.messages.length === 0 ? conversation.id : null;
        } catch {
          return null;
        }
      }),
    )
  ).filter(Boolean);
  for (const id of emptyIds) {
    try {
      await deleteConversation(id);
    } catch {
      continue;
    }
  }
}

async function createConversation() {
  if (!state.project?.available) {
    showError("Select an available project before creating a session.");
    return;
  }
  if (!elements.providerSelect.value || !elements.modelSelect.value) {
    showError("Choose an available provider and model first.");
    return;
  }
  const data = await jsonRequest("/api/conversations", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider_id: elements.providerSelect.value,
      model_id: elements.modelSelect.value,
    }),
  });
  state.conversation = data.conversation;
  state.conversationId = data.conversation.id;
  resetChangeReviewContext();
  resetConversation();
  updateConversationHeading();
  setConversationStatus(null);
  await pruneEmptyConversations(state.conversationId);
  await loadConversations();
  await loadChangeReview({ full: true });
  await loadChangeInbox();
}

function restoreConversationMessages(records) {
  const toolResults = new Map(
    records
      .filter(({ message }) => message.role === "tool" && message.tool_call_id)
      .map((record) => [record.message.tool_call_id, record.message]),
  );
  elements.transcript.replaceChildren(elements.emptyState);
  elements.emptyState.hidden = true;
  for (const record of records) {
    const message = record.message;
    if (message.role === "system" || message.role === "tool") continue;
    const content = typeof message.content === "string" ? message.content : "";
    renderMessage(
      message.role,
      content || (message.role === "assistant" && message.tool_calls?.length ? "Requested project tools." : ""),
    );
    for (const call of message.tool_calls || []) {
      let result = toolResults.get(call.id);
      try {
        result = result ? JSON.parse(result.content) : null;
      } catch {
        result = { ok: false, error: "Saved tool result could not be decoded." };
      }
      updateToolActivity({
        id: call.id,
        name: call.function?.name || "project tool",
        arguments: (() => {
          try {
            return JSON.parse(call.function?.arguments || "{}");
          } catch {
            return {};
          }
        })(),
        status: result ? (result.ok === false ? "error" : "complete") : "running",
        result,
      });
    }
    if (!record.complete) setConversationStatus("interrupted");
  }
  elements.transcript.scrollTop = elements.transcript.scrollHeight;
}

async function openConversation(conversationId) {
  if (state.controller) return;
  const data = await jsonRequest(`/api/conversations/${conversationId}`);
  state.conversation = data.conversation;
  state.conversationId = data.conversation.id;
  resetChangeReviewContext();
  state.messages = data.messages.map((record) => record.message);
  setProject(data.project);
  resetConversation();
  state.messages = data.messages.map((record) => record.message);
  updateConversationHeading();
  setConversationStatus(data.conversation.status);
  restoreConversationMessages(data.messages);

  if (data.project.available) {
    await loadTree();
  } else {
    elements.fileTree.replaceChildren();
    elements.explorerStatus.textContent = "This session’s project directory is unavailable.";
  }

  const provider = data.conversation.provider_id;
  if (provider && !state.providers.includes(provider)) {
    state.providers.push(provider);
    const option = document.createElement("option");
    option.value = provider;
    option.textContent = `${provider} (not currently listed)`;
    elements.providerSelect.append(option);
  }
  if (provider) {
    elements.providerSelect.value = provider;
    await loadModels(provider, {
      preferredModel: data.conversation.model_id,
      persistSelection: false,
    });
  }
  await loadChangeReview({ full: true });
  await loadChangeInbox();
  renderConversationList();
}

async function persistConversationMessage(
  conversationId,
  id,
  message,
  { complete = true, revision = 0, provider_id, model_id } = {},
) {
  return jsonRequest(`/api/conversations/${conversationId}/messages`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      message_id: id,
      message,
      complete,
      revision,
      provider_id,
      model_id,
    }),
  });
}

async function updateConversationRunStatus(status) {
  if (!state.conversationId) return;
  await jsonRequest(`/api/conversations/${state.conversationId}/status`, {
    method: "PUT",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ status }),
  });
  if (state.conversation) state.conversation.status = status;
  setConversationStatus(status);
  await loadConversations();
}

async function loadHistory() {
  const response = await fetch("/api/requests?limit=30");
  if (!response.ok) throw new Error("Could not load local request history.");
  const data = await response.json();
  elements.historyList.replaceChildren();
  if (data.requests.length === 0) {
    const empty = document.createElement("li");
    empty.className = "history-empty";
    empty.textContent = "No requests recorded yet. Your agent activity will appear here.";
    elements.historyList.append(empty);
    return;
  }
  for (const entry of data.requests) {
    const item = document.createElement("li");
    item.className = "history-entry";
    const top = document.createElement("div");
    top.className = "history-entry-top";
    const model = document.createElement("span");
    model.className = "history-model";
    model.textContent = entry.model;
    const result = document.createElement("span");
    result.className = `history-result${entry.success ? "" : " history-result-failed"}`;
    result.textContent = entry.success ? "OK" : (entry.error_code || "ERROR").toUpperCase();
    top.append(model, result);
    const bottom = document.createElement("div");
    bottom.className = "history-entry-bottom";
    const time = document.createElement("time");
    time.dateTime = entry.created_at;
    time.textContent = new Date(entry.created_at).toLocaleString();
    const duration = document.createElement("span");
    duration.textContent = `${(entry.duration_ms / 1000).toFixed(2)} s`;
    bottom.append(time, duration);
    if (Number.isFinite(entry.prompt_chars) || Number.isFinite(entry.response_chars)) {
      const meta = document.createElement("div");
      meta.className = "history-req-meta";
      const parts = [];
      if (Number.isFinite(entry.prompt_chars)) parts.push(`${entry.prompt_chars.toLocaleString()} prompt chars`);
      if (Number.isFinite(entry.response_chars)) parts.push(`${entry.response_chars.toLocaleString()} response chars`);
      meta.textContent = parts.join(" · ");
      bottom.append(meta);
    }
    item.append(top, bottom);
    elements.historyList.append(item);
  }
}

function scheduleAssistantProgress(conversationId, id, message, provider, model) {
  state.progressRevision += 1;
  state.progressPending = {
    conversationId,
    id,
    message,
    provider_id: provider,
    model_id: model,
    revision: state.progressRevision,
  };
  if (state.progressTimer === null) {
    state.progressTimer = window.setTimeout(() => {
      state.progressTimer = null;
      flushAssistantProgress().catch((error) => {
        state.progressError = error;
        showError(`Could not save the partial assistant response: ${error.message}`);
      });
    }, 350);
  }
}

async function flushAssistantProgress() {
  if (state.progressTimer !== null) {
    window.clearTimeout(state.progressTimer);
    state.progressTimer = null;
  }
  if (state.progressError) throw state.progressError;
  const pending = state.progressPending;
  state.progressPending = null;
  if (!pending) return;
  await persistConversationMessage(pending.conversationId, pending.id, pending.message, {
    complete: false,
    revision: pending.revision,
    provider_id: pending.provider_id,
    model_id: pending.model_id,
  });
}

async function sendMessage(event) {
  event.preventDefault();
  clearError();
  const content = elements.messageInput.value.trim();
  if (!content || state.controller || !state.project?.available) return;

  if (!state.conversationId) {
    try {
      await createConversation();
    } catch (error) {
      showError(error.message);
      return;
    }
  }

  const conversationId = state.conversationId;
  const provider = elements.providerSelect.value;
  const model = elements.modelSelect.value;
  const project = state.project;
  const requestId = crypto.randomUUID();
  const systemMessage = state.messages.find((message) => message.role === "system") || {
    role: "system",
    content: `You are a coding assistant for the selected project "${project.name}". Use the read-only project tools to inspect actual source files before answering questions about project structure or behavior. Never claim to have read a file unless a read_file tool call succeeded. When asked to change files, use create_file, edit_file, apply_patch, or delete_file to propose the exact changes; the local user must explicitly approve the operation, individually or through the validated approve-all action, before it can modify disk. Never state that a change was applied unless its tool result says status "applied". A rejection, validation error, stale-file error, or failed apply means no change was made (unless a rollback failure is explicitly reported). All paths are relative to the selected project root. Do not use shell, terminal, Git, package installation, or arbitrary filesystem access. Never propose changes to the coding lab's own source or application-managed data. If this conversation was interrupted and you are resuming, check existing change proposals (visible to the user in Change History, retrievable via GET /api/change-proposals) before proposing a file again. A proposal left in 'proposed' or 'approved' status is still awaiting or mid-approval, not failed; do not assume a prior proposal failed unless its result explicitly says status 'rejected', 'failed', or an error code other than 'review_pending'/'interrupted'.`,
  };
  const userMessage = { role: "user", content };
  const requestMessages = state.messages.some((message) => message.role === "system")
    ? [...state.messages, userMessage]
    : [systemMessage, ...state.messages, userMessage];
  if (JSON.stringify(requestMessages).length > 1_000_000) {
    showError("This conversation reached the 1,000,000 character limit. Start a new conversation to continue.");
    return;
  }

  try {
    if (!state.messages.some((message) => message.role === "system")) {
      await persistConversationMessage(conversationId, crypto.randomUUID(), systemMessage);
      state.messages.push(systemMessage);
    }
    if (state.conversation?.provider_id !== provider || state.conversation?.model_id !== model) {
      const updated = await jsonRequest(`/api/conversations/${conversationId}`, {
        method: "PATCH",
        headers: { "Content-Type": "application/json" },
        body: JSON.stringify({ provider_id: provider, model_id: model }),
      });
      state.conversation = updated.conversation;
    }
    await persistConversationMessage(conversationId, crypto.randomUUID(), userMessage);
    state.messages.push(userMessage);
    await updateConversationRunStatus("running");
  } catch (error) {
    showError(`Could not save this message locally: ${error.message}`);
    return;
  }

  renderMessage("user", content);
  elements.messageInput.value = "";
  adjustTextareaHeight(elements.messageInput);
  const assistantContent = renderMessage("assistant", "");
  const startedAt = performance.now();
  const controller = new AbortController();
  elements.tokenUsage.textContent = "";
  state.controller = controller;
  state.progressError = null;
  state.progressPending = null;
  state.progressRevision = 0;
  currentToolGroup = null;
  const thinking = document.createElement("div");
  thinking.className = "status-line status-line-thinking";
  thinking.innerHTML = `<span class="status-dot-pulse"></span><span class="status-line-text">Thinking…</span>`;
  elements.transcript.append(thinking);
  scrollIfAtBottom();
  updateControls();
  setActivity("Thinking…");

  let responseText = "";
  let streamer = null;
  let errorCode = null;
  let failureMessage = "";
  let loggedPromptChars = JSON.stringify(requestMessages).length;
  let agentExhausted = false;
  try {
    const result = await runAgentTurn({
      puter: window.puter,
      messages: requestMessages,
      model,
      provider,
      projectId: project.id,
      conversationId,
      signal: controller.signal,
      onProposal: proposeChangesFromModel,
      onText: (chunk) => {
        setActivity("Writing the answer…");
        thinking.remove();
        if (!streamer) streamer = createTextStreamer(assistantContent);
        responseText += chunk;
        streamer.push(chunk);
      },
      onAssistantProgress: ({ id, message }) => {
        scheduleAssistantProgress(conversationId, id, message, provider, model);
      },
      onMessage: async ({ id, message, provider_id, model_id }) => {
        await flushAssistantProgress();
        await persistConversationMessage(conversationId, id, message, {
          complete: true,
          revision: state.progressRevision + 1,
          provider_id,
          model_id,
        });
        state.messages.push(message);
      },
      onTool: async (activity) => {
        updateToolActivity(activity);
      },
      onUsage: (usage) => {
        const { inputTokens, outputTokens } = usage;
        if (Number.isFinite(inputTokens) && Number.isFinite(outputTokens)) {
          elements.tokenUsage.textContent = `${inputTokens} in / ${outputTokens} out`;
          updateStatusStrip();
        }
      },
      onLimitReached: showError,
    });
    responseText = result.responseText;
    state.messages = result.messages;
    agentExhausted = result.exhausted;
    if (!responseText && !result.exhausted) {
      assistantContent.textContent = "The model returned no text.";
      responseText = assistantContent.textContent;
    }
  } catch (error) {
    errorCode = errorCodeFor(error);
    failureMessage = errorMessageFor(error);
    if (!responseText) assistantContent.closest(".message")?.remove();
    if (errorCode !== "cancelled") showError(failureMessage);
    else elements.requestDuration.textContent = "Request stopped";
  } finally {
    const durationMs = Math.max(0, Math.round(performance.now() - startedAt));
    try {
      await flushAssistantProgress();
    } catch (error) {
      errorCode ||= "unknown";
      failureMessage = `Could not persist the partial response: ${error.message}`;
      showError(failureMessage);
    }
    const finalStatus = errorCode || agentExhausted ? "interrupted" : "idle";
    try {
      await updateConversationRunStatus(finalStatus);
    } catch (error) {
      showError(`Could not update conversation status: ${error.message}`);
    }
    state.controller = null;
    setActivity(null);
    updateControls();
    if (finalStatus === "interrupted") {
      try {
        await openConversation(conversationId);
      } catch (error) {
        showError(`Could not restore the interrupted conversation: ${error.message}`);
      }
    }
    if (errorCode !== "cancelled") {
      elements.requestDuration.textContent = `Last request: ${(durationMs / 1000).toFixed(2)} s`;
    }
    try {
      await recordRequest({
        request_id: requestId,
        model,
        duration_ms: durationMs,
        success: errorCode === null,
        prompt_chars: Math.min(1_000_000, loggedPromptChars),
        response_chars: responseText.length,
        error_code: errorCode,
      });
    } catch (error) {
      showError(`${failureMessage ? `${failureMessage} ` : ""}${error.message}`);
    }
  }
}

async function recordRequest(entry) {
  const response = await fetch("/api/requests", {
    method: "POST",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify(entry),
  });
  if (!response.ok) throw new Error("The local activity record could not be saved.");
  await loadHistory();
}

function adjustTextareaHeight(textarea) {
  textarea.style.height = "auto";
  const style = getComputedStyle(textarea);
  const fontSize = parseFloat(style.fontSize) || 14;
  const lineHeight = parseFloat(style.lineHeight) || fontSize * 1.5; // already in px
  const padding = (parseFloat(style.paddingTop) || 0) + (parseFloat(style.paddingBottom) || 0);
  const maxRows = Number(textarea.dataset.maxRows || 8);
  const max = lineHeight * maxRows + padding;
  textarea.style.height = `${Math.min(Math.max(textarea.scrollHeight, lineHeight + padding), max)}px`;
}

function handleComposerKeydown(event) {
  if (event.target !== elements.messageInput) return;
  if (event.key === "Enter" && !event.shiftKey && !event.ctrlKey && !event.metaKey) {
    event.preventDefault();
    elements.chatForm.requestSubmit();
  }
}

function handleGlobalKeydown(event) {
  // Ignore shortcuts when typing in editable fields (except Enter handled above).
  const editable = event.target.tagName === "TEXTAREA" || event.target.tagName === "INPUT" || event.target.isContentEditable;
  if (event.key === "n" && !event.ctrlKey && !event.metaKey && !editable) {
    createConversation().catch((error) => showError(error.message));
  }
  if (event.key === "/" && !editable) {
    elements.messageInput.disabled || elements.messageInput.focus();
    elements.messageInput.value = (elements.messageInput.value || "").trim() ? elements.messageInput.value : "/";
    if (!elements.messageInput.value.includes("/")) elements.messageInput.value = "/";
    elements.messageInput.focus();
  }
  if (event.key === "?" && !editable) {
    const shortcuts = [
      "N — New session",
      "/ — Focus composer",
      "? — Show shortcuts",
      "Ctrl+B — Toggle sidebar",
      "Enter — Submit message",
      "Ctrl+Enter — Submit message",
      "Esc — Stop generation",
    ];
    showError(shortcuts.join("  ·  "));
  }
  if (event.key === "b" && (event.ctrlKey || event.metaKey) && !editable) {
    event.preventDefault();
    toggleSidebar();
  }
  if (event.key === "Enter" && event.ctrlKey && !editable && event.target === elements.messageInput) {
    event.preventDefault();
    elements.chatForm.requestSubmit();
  }
  if (event.key === "Escape" || event.key === "Esc") {
    if (elements.modelPopover && !elements.modelPopover.hidden) {
      hideModelPopover();
      return;
    }
    if (state.controller) {
      state.controller.abort();
    }
  }
}

elements.authButton.addEventListener("click", async () => {
  const signedIn = Boolean(window.puter?.auth?.isSignedIn?.());
  if (signedIn) return;
  try {
    await window.puter.auth.signIn();
    await refreshCatalogue();
  } catch (error) {
    showError(errorMessageFor(error));
  } finally {
    updateControls();
  }
});
elements.chatForm.addEventListener("submit", sendMessage);
elements.stopButton.addEventListener("click", () => state.controller?.abort());
elements.newConversation.addEventListener("click", () => {
  createConversation().catch((error) => showError(error.message));
});
elements.projectForm.addEventListener("submit", (event) => {
  event.preventDefault();
  selectProject(elements.projectPathInput.value.trim());
});
document.querySelector("#change-project").addEventListener("click", () => {
  elements.projectForm.hidden = false;
  elements.projectPathInput.focus();
});
elements.projectCancel.addEventListener("click", () => {
  elements.projectForm.hidden = true;
  elements.projectPathInput.value = "";
});
elements.browseProject.addEventListener("click", browseProject);
elements.refreshTree.addEventListener("click", () => {
  loadTree().catch((error) => {
    elements.explorerStatus.textContent = error.message;
  });
});
elements.searchForm.addEventListener("submit", searchProject);
elements.refreshHistory.addEventListener("click", () => {
  loadHistory().catch((error) => showError(error.message));
});
elements.refreshChangeHistory.addEventListener("click", () => {
  loadChangeHistory().catch((error) => showError(error.message));
});
elements.changeHistoryPending.addEventListener("click", () => {
  if (elements.changeHistoryGroup && elements.changeHistoryGroup.open === false) {
    elements.changeHistoryGroup.open = true;
  }
  const firstPending = elements.changeHistoryList.querySelector(".change-history-entry.is-pending");
  if (firstPending) firstPending.scrollIntoView({ block: "nearest" });
});
elements.refreshCatalogue.addEventListener("click", () => {
  refreshCatalogue().catch((error) => {
    elements.catalogueStatus.textContent = `Catalogue refresh failed: ${error.message}`;
  });
});
elements.providerSelect.addEventListener("change", () => {
  state.savedSelection.model = null;
  state.savedSelection.provider = elements.providerSelect.value;
  loadModels(elements.providerSelect.value)
    .then(() => {})
    .catch((error) => showError(error.message));
});
elements.modelSearch.addEventListener("input", () => renderModelOptions(elements.modelSelect.value));
elements.modelSelect.addEventListener("change", () => {
  const model = state.models.find((candidate) => modelIdentifier(candidate) === elements.modelSelect.value);
  renderModelDetails(model);
  showModelPopover(model);
  positionModelPopover();
  state.savedSelection.provider = elements.providerSelect.value;
  state.savedSelection.model = elements.modelSelect.value;
  writeModelSelection(browserStorage, state.savedSelection.provider, state.savedSelection.model);
  updateControls();
});
elements.themeToggle.addEventListener("click", toggleTheme);
elements.historyToggle.addEventListener("click", () => {
  const panel = document.getElementById("history-panel");
  const expanded = elements.historyToggle.getAttribute("aria-expanded") === "true";
  const show = !expanded;
  elements.historyToggle.setAttribute("aria-expanded", String(show));
  panel.classList.toggle("hidden", !show);
});
elements.changeReviewToggle.addEventListener("click", () => {
  const conversationId = state.conversationId;
  if (!conversationId) return;
  const pendingIds = pendingOperationIds([...state.changeProposals.values()]);
  if (state.changeReviewOpen) {
    state.changeReviewManual.set(conversationId, { open: false, pendingIds });
  } else {
    state.changeReviewManual.set(conversationId, { open: true, pendingIds });
  }
  renderChangeReview();
});
document.addEventListener("click", (event) => {
  if (!elements.modelPopover || elements.modelPopover.hidden) return;
  if (event.target.closest("#model-popover") || event.target === elements.modelSelect) return;
  hideModelPopover();
});
window.addEventListener("resize", () => positionModelPopover());
elements.messageInput.addEventListener("input", () => {
  adjustTextareaHeight(elements.messageInput);
});
elements.messageInput.addEventListener("keydown", handleComposerKeydown);
elements.sidebarToggle.addEventListener("click", toggleSidebar);
document.querySelectorAll(".suggestion").forEach((button) =>
  button.addEventListener("click", () => {
    elements.messageInput.value = button.dataset.prompt;
    adjustTextareaHeight(elements.messageInput);
    elements.messageInput.focus();
  }),
);

async function saveConversationModelSelection() {
  if (!state.conversationId || !elements.providerSelect.value || !elements.modelSelect.value) return;
  const updated = await jsonRequest(`/api/conversations/${state.conversationId}`, {
    method: "PATCH",
    headers: { "Content-Type": "application/json" },
    body: JSON.stringify({
      provider_id: elements.providerSelect.value,
      model_id: elements.modelSelect.value,
    }),
  });
  state.conversation = updated.conversation;
  await loadConversations();
}

if (window.matchMedia("(max-width: 900px)").matches) toggleSidebar();

async function initialize() {
  applyTheme(state.theme);
  updateThemeToggle();
  await Promise.all([checkBackend(), loadProject()]);
  checkPuter();
  await loadProviders();
  const [conversations] = await Promise.all([loadConversations(), loadHistory()]);
  await pruneEmptyConversations(conversations.active_conversation_id || state.conversationId);
  if (conversations.active_conversation_id) {
    await openConversation(conversations.active_conversation_id);
  } else {
    state.conversation = null;
    state.conversationId = null;
    resetChangeReviewContext();
    resetConversation();
    updateConversationHeading();
    await loadChangeReview({ full: true });
    await loadChangeInbox();
  }

  adjustTextareaHeight(elements.messageInput);
}

async function checkBackend() {
  try {
    const response = await fetch("/api/health");
    if (!response.ok) throw new Error("Backend health check failed.");
    if (elements.statusDotBackend) elements.statusDotBackend.className = "status-dot connected";
    if (elements.statusBackend) elements.statusBackend.textContent = "Backend";
  } catch {
    if (elements.statusDotBackend) elements.statusDotBackend.className = "status-dot error";
    if (elements.statusBackend) elements.statusBackend.textContent = "Backend";
    showError("The local application backend could not be reached. Reload the page after restarting it.");
  }
}

function checkPuter() {
  if (!window.puter?.auth) {
    if (elements.statusDotAuth) elements.statusDotAuth.className = "status-dot error";
    if (elements.statusAuth) elements.statusAuth.textContent = "Puter";
    elements.authButton.disabled = true;
    showError("The Puter.js SDK did not load. Check your internet connection and reload.");
    return;
  }
  const signedIn = window.puter.auth.isSignedIn();
  if (elements.statusDotAuth) elements.statusDotAuth.className = `status-dot${signedIn ? " connected" : ""}`;
  if (elements.statusAuth) elements.statusAuth.textContent = signedIn ? "Puter" : "Puter";
  updateControls();
}

async function signIn() {
  clearError();
  try {
    await window.puter.auth.signIn();
    if (elements.statusDotAuth) elements.statusDotAuth.className = "status-dot connected";
    await refreshCatalogue();
  } catch (error) {
    if (elements.statusDotAuth) elements.statusDotAuth.className = "status-dot error";
    showError(errorMessageFor(error));
  } finally {
    updateControls();
  }
}

window.addEventListener("keydown", handleGlobalKeydown);

initialize().catch((error) => {
  showError(error.message);
  if (elements.statusDotBackend) elements.statusDotBackend.className = "status-dot error";
});
