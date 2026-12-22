const PROVIDER_SELECTION_KEY = "puter-lab.provider";
const MODEL_SELECTION_KEY = "puter-lab.model";

export function createModelCatalogue({ ai, now = () => Date.now(), ttlMs = 60_000 }) {
  let providersCache = null;
  let providersRequest = null;
  const modelsCache = new Map();
  const modelsRequests = new Map();

  async function listProviders({ refresh = false } = {}) {
    if (refresh) providersCache = null;
    if (providersCache && providersCache.expiresAt > now()) return [...providersCache.value];
    if (providersRequest) return [...await providersRequest];
    if (typeof ai?.listModelProviders !== "function") {
      throw new Error("Puter.js provider discovery is unavailable.");
    }

    providersRequest = (async () => {
      const providers = await ai.listModelProviders();
      if (!Array.isArray(providers)) throw new Error("Puter returned an invalid provider catalogue.");
      const uniqueProviders = [...new Set(
        providers.filter((provider) => typeof provider === "string" && provider.trim())
          .map((provider) => provider.trim()),
      )];
      providersCache = { value: uniqueProviders, expiresAt: now() + ttlMs };
      return uniqueProviders;
    })();

    try {
      return [...await providersRequest];
    } finally {
      providersRequest = null;
    }
  }

  async function listModels(provider = null, { refresh = false } = {}) {
    const key = provider ?? "";
    if (refresh) modelsCache.delete(key);
    const cached = modelsCache.get(key);
    if (cached && cached.expiresAt > now()) return [...cached.value];
    if (modelsRequests.has(key)) return [...await modelsRequests.get(key)];
    if (typeof ai?.listModels !== "function") {
      throw new Error("Puter.js model discovery is unavailable.");
    }

    const request = (async () => {
      const models = await ai.listModels(provider);
      if (!Array.isArray(models)) throw new Error("Puter returned an invalid model catalogue.");
      const validModels = models.filter((model) => model && typeof model === "object" && !Array.isArray(model));
      modelsCache.set(key, { value: validModels, expiresAt: now() + ttlMs });
      return validModels;
    })();
    modelsRequests.set(key, request);

    try {
      return [...await request];
    } finally {
      modelsRequests.delete(key);
    }
  }

  function clear() {
    providersCache = null;
    modelsCache.clear();
  }

  return { listProviders, listModels, clear };
}

export function modelIdentifier(model) {
  if (typeof model?.puterId === "string" && model.puterId.trim()) return model.puterId.trim();
  if (typeof model?.id === "string" && model.id.trim()) return model.id.trim();
  return null;
}

export function modelLabel(model) {
  const identifier = modelIdentifier(model);
  return typeof model?.name === "string" && model.name.trim()
    ? model.name.trim()
    : identifier || "Unnamed model";
}

export function metadataValue(value) {
  if (value === undefined || value === null) return "Not provided";
  if (typeof value === "string" || typeof value === "number" || typeof value === "boolean") {
    return String(value);
  }
  if (Array.isArray(value)) return value.length ? value.join(", ") : "Not provided";
  return JSON.stringify(value);
}

export function toolCallingStatus(value) {
  return typeof value === "boolean" ? (value ? "Supported" : "Not supported") : "Not provided";
}

export const THEME_CYCLE = ["dark", "light", "system"];

export function nextTheme(current, cycle = THEME_CYCLE) {
  const index = cycle.indexOf(current);
  return cycle[(index + 1) % cycle.length] ?? cycle[0];
}

export function modelMetadataRows(model) {
  const rows = [];
  rows.push(["Provider", model?.provider || "Not provided"]);
  if (model?.id && model?.puterId && model.id !== model.puterId) rows.push(["Model ID", model.id]);
  rows.push(["Context window", metadataValue(model?.context)]);
  rows.push(["Maximum output tokens", metadataValue(model?.max_tokens)]);
  if (model?.description) rows.push(["Description", model.description]);
  rows.push(["Modalities", metadataValue(model?.modalities)]);
  rows.push(["Tool calling", toolCallingStatus(model?.tool_call)]);
  return rows;
}

export function filterModels(models, provider, query = "") {
  const normalizedQuery = query.trim().toLocaleLowerCase();
  return models.filter((model) => {
    if (provider && model.provider && model.provider !== provider) return false;
    if (!normalizedQuery) return true;
    const searchable = [model.name, model.id, model.puterId, ...(Array.isArray(model.aliases) ? model.aliases : [])]
      .filter((value) => typeof value === "string")
      .join(" ")
      .toLocaleLowerCase();
    return searchable.includes(normalizedQuery);
  });
}

export function readModelSelection(storage) {
  try {
    return {
      provider: storage.getItem(PROVIDER_SELECTION_KEY),
      model: storage.getItem(MODEL_SELECTION_KEY),
    };
  } catch {
    return { provider: null, model: null };
  }
}

export function writeModelSelection(storage, provider, model) {
  try {
    if (provider) storage.setItem(PROVIDER_SELECTION_KEY, provider);
    if (model) storage.setItem(MODEL_SELECTION_KEY, model);
    return true;
  } catch {
    return false;
  }
}
