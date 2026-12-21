import { runAgentTurn } from "./agent.mjs";
import {
  createModelCatalogue,
  filterModels,
  metadataValue,
  modelIdentifier,
  modelLabel,
  readModelSelection,
  toolCallingStatus,
  writeModelSelection,
} from "./catalogue.mjs";

let browserStorage = null;
try {
  browserStorage = window.localStorage;
} catch {
  // Storage can be unavailable in restricted browser contexts.
}

const state = {
  models: [],
  providers: [],
  catalogue: null,
  catalogueLoading: false,
  savedSelection: readModelSelection(browserStorage),
  messages: [],
  project: null,
  controller: null,
  toolActivities: new Map(),
};

const elements = {
  authButton: document.querySelector("#auth-button"),
  authStatus: document.querySelector("#auth-status"),
  backendStatus: document.querySelector("#backend-status"),
  browseProject: document.querySelector("#browse-project"),
  chatForm: document.querySelector("#chat-form"),
  catalogueStatus: document.querySelector("#catalogue-status"),
  conversation: document.querySelector("#conversation"),
  emptyState: document.querySelector("#empty-state"),
  errorBanner: document.querySelector("#error-banner"),
  explorerStatus: document.querySelector("#explorer-status"),
  filePreview: document.querySelector("#file-preview-content"),
  fileTree: document.querySelector("#file-tree"),
  historyList: document.querySelector("#history-list"),
  messageInput: document.querySelector("#message-input"),
  modelSelect: document.querySelector("#model-select"),
  modelDetails: document.querySelector("#model-details"),
  modelSearch: document.querySelector("#model-search"),
  providerSelect: document.querySelector("#provider-select"),
  previewMeta: document.querySelector("#preview-meta"),
  previewTitle: document.querySelector("#preview-title"),
  projectForm: document.querySelector("#project-form"),
  projectIndicator: document.querySelector("#project-indicator"),
  projectMessage: document.querySelector("#project-message"),
  projectName: document.querySelector("#project-name"),
  projectPath: document.querySelector("#project-path"),
  projectPathInput: document.querySelector("#project-path-input"),
  projectSubmit: document.querySelector("#project-submit"),
  refreshHistory: document.querySelector("#refresh-history"),
  refreshCatalogue: document.querySelector("#refresh-catalogue"),
  refreshTree: document.querySelector("#refresh-tree"),
  requestDuration: document.querySelector("#request-duration"),
  searchCase: document.querySelector("#search-case"),
  searchExtensions: document.querySelector("#search-extensions"),
  searchForm: document.querySelector("#search-form"),
  searchQuery: document.querySelector("#search-query"),
  searchResults: document.querySelector("#search-results"),
  searchScope: document.querySelector("#search-scope"),
  sendButton: document.querySelector("#send-button"),
  stopButton: document.querySelector("#stop-button"),
  tokenUsage: document.querySelector("#token-usage"),
};

function setStatus(element, label, tone) {
  element.textContent = label;
  element.className = `status-pill status-${tone}`;
}

function showError(message) {
  elements.errorBanner.textContent = message;
  elements.errorBanner.hidden = false;
}

function clearError() {
  elements.errorBanner.textContent = "";
  elements.errorBanner.hidden = true;
}

function updateControls() {
  const signedIn = Boolean(window.puter?.auth?.isSignedIn?.());
  const busy = state.controller !== null;
  const hasProject = Boolean(state.project?.available);
  const hasSelectedModel = Boolean(elements.modelSelect.value);

  elements.authButton.disabled = !window.puter?.auth || busy;
  elements.authButton.textContent = signedIn ? "Signed in with Puter" : "Sign in with Puter";
  elements.messageInput.disabled = !signedIn || !hasProject || busy || state.catalogueLoading || !hasSelectedModel;
  elements.modelSelect.disabled = busy || state.catalogueLoading || elements.modelSelect.options.length === 0;
  elements.providerSelect.disabled = busy || state.providers.length === 0 || state.catalogueLoading;
  elements.modelSearch.disabled = state.models.length === 0 || state.catalogueLoading;
  elements.refreshCatalogue.disabled = state.catalogueLoading;
  elements.sendButton.disabled = !signedIn || !hasProject || busy || state.catalogueLoading || !hasSelectedModel;
  elements.stopButton.disabled = !busy;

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
    copyButton.className = "message-copy";
    copyButton.type = "button";
    copyButton.textContent = "Copy response";
    copyButton.setAttribute("aria-label", "Copy assistant response");
    copyButton.disabled = !text;
    copyButton.addEventListener("click", async () => {
      try {
        if (!navigator.clipboard?.writeText) {
          throw new Error("Clipboard access is unavailable in this browser.");
        }
        await navigator.clipboard.writeText(content.textContent);
        copyButton.textContent = "Copied";
        window.setTimeout(() => {
          copyButton.textContent = "Copy response";
        }, 1500);
      } catch {
        copyButton.textContent = "Copy failed";
        copyButton.title = "Clipboard access failed. Select and copy the response manually.";
      }
    });
  }
  const content = document.createElement("span");
  content.className = "message-content";
  content.textContent = text;
  if (copyButton) message.append(copyButton);
  message.append(content);
  elements.conversation.append(message);
  elements.conversation.scrollTop = elements.conversation.scrollHeight;
  return content;
}

function resetConversation() {
  state.messages = [];
  state.toolActivities.clear();
  elements.conversation.replaceChildren(elements.emptyState);
  elements.emptyState.hidden = false;
  elements.requestDuration.textContent = "No requests yet";
  elements.tokenUsage.textContent = "";
}

function formatBytes(bytes) {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(1)} MB`;
}

function setProject(project) {
  state.project = project;
  if (!project) {
    elements.projectName.textContent = "No project selected";
    elements.projectPath.textContent = "Choose a local directory to enable read-only project tools.";
    elements.projectPathInput.value = "";
    setStatus(elements.projectIndicator, "No project selected", "neutral");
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
    setStatus(
      elements.projectIndicator,
      project.available ? `Project: ${project.name}` : "Project unavailable",
      project.available ? "connected" : "error",
    );
    if (!project.available) {
      elements.explorerStatus.textContent = "This directory is no longer available. Select it again to continue.";
    }
  }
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
    resetConversation();
    elements.searchResults.replaceChildren();
    elements.projectMessage.textContent = "Project opened. AI tools are read-only.";
    await loadTree();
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
  label.textContent = `${entry.kind === "directory" ? "[DIR] " : ""}${entry.name}`;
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
    more.className = "tree-truncated";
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
    : "This project directory is empty.";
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
    elements.previewMeta.textContent = `${formatBytes(data.size_bytes)}${data.extension || ""}`;
  } catch (error) {
    elements.filePreview.textContent = error.message;
    elements.previewMeta.textContent = "Unavailable";
  }
}

function renderSearchResults(data) {
  elements.searchResults.replaceChildren();
  if (data.matches.length === 0) {
    const empty = document.createElement("li");
    empty.className = "search-empty";
    empty.textContent = "No matches found.";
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
      snippet.className = "search-result-snippet";
      snippet.textContent = match.snippet;
      button.append(snippet);
    }
    button.addEventListener("click", () => previewFile(match.path));
    item.append(button);
    elements.searchResults.append(item);
  }
  if (data.truncated) {
    const note = document.createElement("li");
    note.className = "search-empty";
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
  searching.className = "search-empty";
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

function updateToolActivity(activity) {
  let entry = state.toolActivities.get(activity.id);
  if (!entry) {
    entry = document.createElement("div");
    entry.className = "tool-activity";
    const label = document.createElement("span");
    label.className = "tool-activity-label";
    label.textContent = toolActivityLabel(activity);
    const status = document.createElement("span");
    status.className = "tool-activity-status";
    entry.append(label, status);
    state.toolActivities.set(activity.id, entry);
    elements.conversation.append(entry);
  }
  const status = entry.querySelector(".tool-activity-status");
  if (activity.status === "running") {
    entry.classList.add("tool-running");
    status.textContent = "Running";
  } else {
    entry.classList.remove("tool-running");
    entry.classList.toggle("tool-failed", activity.status === "error");
    if (activity.status === "error") {
      status.textContent = `Error: ${activity.result?.error || "Tool failed"}`;
    } else {
      const result = activity.result?.result;
      const count = Array.isArray(result?.entries)
        ? `${result.entries.length} entries`
        : Array.isArray(result?.matches)
          ? `${result.matches.length} matches`
          : null;
      status.textContent = count ? `Complete · ${count}` : "Complete";
    }
  }
  elements.conversation.scrollTop = elements.conversation.scrollHeight;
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
  if (selected) {
    elements.modelSelect.value = modelIdentifier(selected);
    renderModelDetails(selected);
    if (persistSelection) {
      state.savedSelection.provider = elements.providerSelect.value;
      state.savedSelection.model = modelIdentifier(selected);
      writeModelSelection(browserStorage, state.savedSelection.provider, state.savedSelection.model);
    }
  } else {
    renderModelDetails(null);
  }
  elements.catalogueStatus.textContent = visibleModels.length
    ? `${visibleModels.length} model${visibleModels.length === 1 ? "" : "s"} available.`
    : (state.models.length ? "No models match this search." : "No models are available for this provider.");
  updateControls();
}

async function loadModels(provider, { refresh = false, preferredModel = "" } = {}) {
  if (!state.catalogue) return;
  state.catalogueLoading = true;
  elements.catalogueStatus.textContent = "Loading models…";
  updateControls();
  try {
    state.models = await state.catalogue.listModels(provider, { refresh });
    renderModelOptions(preferredModel || state.savedSelection.model || "", true);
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

async function loadProviders({ refresh = false, preferredProvider = elements.providerSelect.value } = {}) {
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
    await loadModels(selectedProvider, { refresh, preferredModel: state.savedSelection.model || "" });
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
  const provider = elements.providerSelect.value || null;
  if (!state.catalogue) {
    await loadProviders();
    return;
  }
  await loadProviders({ refresh: true, preferredProvider: provider });
}

async function loadHistory() {
  const response = await fetch("/api/requests?limit=30");
  if (!response.ok) throw new Error("Could not load local request history.");
  const data = await response.json();
  elements.historyList.replaceChildren();
  if (data.requests.length === 0) {
    const empty = document.createElement("li");
    empty.className = "history-empty";
    empty.textContent = "No requests recorded yet.";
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
    item.append(top, bottom);
    elements.historyList.append(item);
  }
}

async function checkBackend() {
  try {
    const response = await fetch("/api/health");
    if (!response.ok) throw new Error("Backend health check failed.");
    setStatus(elements.backendStatus, "Local backend connected", "connected");
  } catch {
    setStatus(elements.backendStatus, "Local backend unavailable", "error");
    showError("The local application backend could not be reached. Reload the page after restarting it.");
  }
}

function checkPuter() {
  if (!window.puter?.auth) {
    setStatus(elements.authStatus, "Puter SDK unavailable", "error");
    elements.authButton.disabled = true;
    showError("The Puter.js SDK did not load. Check your internet connection and reload.");
    return;
  }
  const signedIn = window.puter.auth.isSignedIn();
  setStatus(
    elements.authStatus,
    signedIn ? "Puter authenticated" : "Puter sign-in required",
    signedIn ? "connected" : "neutral",
  );
  updateControls();
}

async function signIn() {
  clearError();
  try {
    await window.puter.auth.signIn();
    setStatus(elements.authStatus, "Puter authenticated", "connected");
    await refreshCatalogue();
  } catch (error) {
    setStatus(elements.authStatus, "Puter sign-in failed", "error");
    showError(errorMessageFor(error));
  } finally {
    updateControls();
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

async function sendMessage(event) {
  event.preventDefault();
  clearError();
  const content = elements.messageInput.value.trim();
  if (!content || state.controller || !state.project?.available) return;

  const userMessage = { role: "user", content };
  const project = state.project;
  const systemMessage = {
    role: "system",
    content: `You are a read-only coding research assistant for the selected project "${project.name}". Use the provided project tools to inspect actual source files before answering questions about project structure or behavior. Never claim to have read a file unless a read_file tool call succeeded. All paths are relative to the selected project root; project tools cannot modify files or run commands.`,
  };
  const messages = [systemMessage, ...state.messages, userMessage];
  const promptChars = JSON.stringify(messages).length;
  if (promptChars > 1_000_000) {
    showError("This conversation reached the 1,000,000 character limit. Start a new conversation to continue.");
    return;
  }

  state.messages.push(userMessage);
  renderMessage("user", content);
  elements.messageInput.value = "";
  const assistantContent = renderMessage("assistant", "");
  const requestId = crypto.randomUUID();
  const model = elements.modelSelect.value;
  const startedAt = performance.now();
  const controller = new AbortController();
  elements.tokenUsage.textContent = "";
  state.controller = controller;
  updateControls();

  let responseText = "";
  let errorCode = null;
  let failureMessage = "";
  let loggedPromptChars = promptChars;
  try {
    const result = await runAgentTurn({
      puter: window.puter,
      messages,
      model,
      projectId: project.id,
      signal: controller.signal,
      onText: (chunk) => {
        responseText += chunk;
        assistantContent.textContent = responseText;
        const copyButton = assistantContent.closest(".message")?.querySelector(".message-copy");
        if (copyButton) copyButton.disabled = !responseText;
        elements.conversation.scrollTop = elements.conversation.scrollHeight;
      },
      onTool: updateToolActivity,
      onUsage: (usage) => {
        const { inputTokens, outputTokens } = usage;
        if (Number.isFinite(inputTokens) && Number.isFinite(outputTokens)) {
          elements.tokenUsage.textContent = `${inputTokens} in / ${outputTokens} out`;
        }
      },
      onLimitReached: showError,
    });
    responseText = result.responseText;
    state.messages = result.messages.filter((message) => message.role !== "system");
    loggedPromptChars = JSON.stringify(result.messages).length;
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
    state.controller = null;
    updateControls();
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

elements.authButton.addEventListener("click", signIn);
elements.chatForm.addEventListener("submit", sendMessage);
elements.stopButton.addEventListener("click", () => state.controller?.abort());
elements.projectForm.addEventListener("submit", (event) => {
  event.preventDefault();
  selectProject(elements.projectPathInput.value.trim());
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
elements.refreshCatalogue.addEventListener("click", () => {
  refreshCatalogue().catch((error) => {
    elements.catalogueStatus.textContent = `Catalogue refresh failed: ${error.message}`;
  });
});
elements.providerSelect.addEventListener("change", () => {
  state.savedSelection.model = null;
  state.savedSelection.provider = elements.providerSelect.value;
  loadModels(elements.providerSelect.value);
});
elements.modelSearch.addEventListener("input", () => renderModelOptions(elements.modelSelect.value));
elements.modelSelect.addEventListener("change", () => {
  const model = state.models.find((candidate) => modelIdentifier(candidate) === elements.modelSelect.value);
  renderModelDetails(model);
  state.savedSelection.provider = elements.providerSelect.value;
  state.savedSelection.model = elements.modelSelect.value;
  writeModelSelection(browserStorage, state.savedSelection.provider, state.savedSelection.model);
});

async function initialize() {
  await Promise.all([checkBackend(), loadProject()]);
  loadHistory().catch((error) => showError(error.message));
  checkPuter();
  await loadProviders();
}

window.addEventListener("load", () => {
  checkPuter();
  if (!state.catalogue && window.puter?.ai) loadProviders();
});

initialize().catch((error) => {
  showError(error.message);
  setStatus(elements.backendStatus, "Local backend unavailable", "error");
});
