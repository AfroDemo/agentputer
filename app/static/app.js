const state = {
  models: [],
  messages: [],
  controller: null,
};

const elements = {
  authButton: document.querySelector("#auth-button"),
  authStatus: document.querySelector("#auth-status"),
  backendStatus: document.querySelector("#backend-status"),
  chatForm: document.querySelector("#chat-form"),
  conversation: document.querySelector("#conversation"),
  emptyState: document.querySelector("#empty-state"),
  errorBanner: document.querySelector("#error-banner"),
  historyList: document.querySelector("#history-list"),
  messageInput: document.querySelector("#message-input"),
  modelSelect: document.querySelector("#model-select"),
  refreshHistory: document.querySelector("#refresh-history"),
  requestDuration: document.querySelector("#request-duration"),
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
  elements.authButton.disabled = !window.puter?.auth || busy;
  elements.authButton.textContent = signedIn ? "Signed in with Puter" : "Sign in with Puter";
  elements.messageInput.disabled = !signedIn || busy || state.models.length === 0;
  elements.modelSelect.disabled = busy || state.models.length === 0;
  elements.sendButton.disabled = !signedIn || busy || state.models.length === 0;
  elements.stopButton.disabled = !busy;
}

function renderMessage(role, text) {
  elements.emptyState.hidden = true;
  const message = document.createElement("article");
  message.className = `message message-${role}`;
  if (role === "assistant") {
    const label = document.createElement("span");
    label.className = "message-label";
    label.textContent = "Assistant";
    message.append(label);
  }
  const content = document.createElement("span");
  content.className = "message-content";
  content.textContent = text;
  message.append(content);
  elements.conversation.append(message);
  elements.conversation.scrollTop = elements.conversation.scrollHeight;
  return content;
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

async function loadConfiguration() {
  const response = await fetch("/api/config");
  if (!response.ok) throw new Error("Could not load local model configuration.");
  const config = await response.json();
  state.models = config.models;
  elements.modelSelect.replaceChildren();
  for (const model of state.models) {
    const option = document.createElement("option");
    option.value = model.id;
    option.textContent = model.label;
    elements.modelSelect.append(option);
  }
  updateControls();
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

async function refreshModelCatalogue() {
  if (!window.puter?.ai?.listModels) return;
  try {
    const available = await window.puter.ai.listModels();
    const availableById = new Map();
    for (const model of available) {
      for (const id of [model.id, model.puterId, ...(model.aliases || [])]) {
        if (typeof id === "string") availableById.set(id, model);
      }
    }
    for (const option of elements.modelSelect.options) {
      const model = availableById.get(option.value);
      if (model?.name) option.textContent = model.name;
    }
  } catch {
    console.warn("Could not refresh the Puter model catalogue.");
  }
}

async function signIn() {
  clearError();
  try {
    await window.puter.auth.signIn();
    setStatus(elements.authStatus, "Puter authenticated", "connected");
    await refreshModelCatalogue();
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
  if (!content || state.controller) return;

  const messages = [...state.messages, { role: "user", content }];
  const promptChars = messages.reduce((total, message) => total + message.content.length, 0);
  if (promptChars > 100_000) {
    showError("This conversation has reached the 100,000 character request limit. Start a new browser session to continue.");
    return;
  }

  state.messages = messages;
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
  try {
    const stream = await window.puter.ai.chat(messages, {
      model,
      stream: true,
      signal: controller.signal,
    });
    if (!stream || typeof stream[Symbol.asyncIterator] !== "function") {
      throw new Error("Puter returned a non-streaming response for a streaming request.");
    }
    for await (const chunk of stream) {
      if (chunk.type === "error") {
        const error = new Error(chunk.message || "The model stream returned an error.");
        error.code = chunk.code;
        throw error;
      }
      if (chunk.type === "text" && typeof chunk.text === "string") {
        responseText += chunk.text;
        assistantContent.textContent = responseText;
        elements.conversation.scrollTop = elements.conversation.scrollHeight;
      }
      if (chunk.type === "usage" && chunk.usageDetails) {
        const { inputTokens, outputTokens } = chunk.usageDetails;
        if (Number.isFinite(inputTokens) && Number.isFinite(outputTokens)) {
          elements.tokenUsage.textContent = `${inputTokens} in / ${outputTokens} out`;
        }
      }
    }
    if (!responseText) {
      assistantContent.textContent = "The model returned no text.";
      responseText = assistantContent.textContent;
    }
    state.messages.push({ role: "assistant", content: responseText });
  } catch (error) {
    errorCode = errorCodeFor(error);
    failureMessage = errorMessageFor(error);
    if (responseText) {
      state.messages.push({ role: "assistant", content: responseText });
    } else {
      assistantContent.closest(".message")?.remove();
    }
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
        prompt_chars: promptChars,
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
elements.refreshHistory.addEventListener("click", () => {
  loadHistory().catch((error) => showError(error.message));
});

async function initialize() {
  await Promise.all([checkBackend(), loadConfiguration()]);
  loadHistory().catch((error) => showError(error.message));
  checkPuter();
  if (window.puter?.auth?.isSignedIn?.()) refreshModelCatalogue();
}

initialize().catch((error) => {
  showError(error.message);
  setStatus(elements.backendStatus, "Local backend unavailable", "error");
});
