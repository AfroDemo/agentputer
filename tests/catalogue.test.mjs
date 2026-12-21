import assert from "node:assert/strict";
import test from "node:test";

import {
  createModelCatalogue,
  filterModels,
  metadataValue,
  modelIdentifier,
  modelLabel,
  readModelSelection,
  toolCallingStatus,
  writeModelSelection,
} from "../app/static/catalogue.mjs";

test("providers and models are discovered dynamically and cached per provider", async () => {
  let providerCalls = 0;
  const modelCalls = [];
  let now = 0;
  const catalogue = createModelCatalogue({
    now: () => now,
    ai: {
      async listModelProviders() {
        providerCalls += 1;
        return ["openai", "anthropic", "openai", null];
      },
      async listModels(provider) {
        modelCalls.push(provider);
        return [{ id: `${provider}/model`, name: "Example" }];
      },
    },
  });

  assert.deepEqual(await catalogue.listProviders(), ["openai", "anthropic"]);
  assert.deepEqual(await catalogue.listProviders(), ["openai", "anthropic"]);
  assert.deepEqual(await catalogue.listModels("openai"), [{ id: "openai/model", name: "Example" }]);
  await catalogue.listModels("openai");
  await catalogue.listModels("anthropic");
  assert.equal(providerCalls, 1);
  assert.deepEqual(modelCalls, ["openai", "anthropic"]);

  now = 60_001;
  await catalogue.listProviders();
  await catalogue.listModels("openai");
  assert.equal(providerCalls, 2);
  assert.deepEqual(modelCalls, ["openai", "anthropic", "openai"]);
});

test("manual refresh reloads providers and models without stale catalogue results", async () => {
  let version = 1;
  const ai = {
    async listModelProviders() {
      return [`provider-${version}`];
    },
    async listModels(provider) {
      return [{ id: `${provider}/model-${version}` }];
    },
  };
  const catalogue = createModelCatalogue({ ai });
  assert.deepEqual(await catalogue.listProviders(), ["provider-1"]);
  assert.deepEqual((await catalogue.listModels("provider-1"))[0].id, "provider-1/model-1");

  version = 2;
  catalogue.clear();
  assert.deepEqual(await catalogue.listProviders({ refresh: true }), ["provider-2"]);
  assert.deepEqual((await catalogue.listModels("provider-2", { refresh: true }))[0].id, "provider-2/model-2");
});

test("provider/model API errors are surfaced and failed requests are retryable", async () => {
  let providerAttempts = 0;
  let modelAttempts = 0;
  const catalogue = createModelCatalogue({
    ai: {
      async listModelProviders() {
        providerAttempts += 1;
        if (providerAttempts === 1) throw new Error("provider service unavailable");
        return [];
      },
      async listModels() {
        modelAttempts += 1;
        return modelAttempts === 1 ? null : [];
      },
    },
  });

  await assert.rejects(catalogue.listProviders(), /provider service unavailable/);
  assert.deepEqual(await catalogue.listProviders(), []);
  await assert.rejects(catalogue.listModels("empty"), /invalid model catalogue/);
  assert.deepEqual(await catalogue.listModels("empty"), []);
});

test("provider and text filters work and missing model identifiers stay unavailable", () => {
  const models = [
    { provider: "openai", id: "openai/gpt-x", name: "GPT X", aliases: ["quick"] },
    { provider: "anthropic", id: "anthropic/claude-y", name: "Claude Y" },
    { provider: "openai", name: "No identifier" },
  ];

  assert.deepEqual(filterModels(models, "openai", "QUICK"), [models[0]]);
  assert.deepEqual(filterModels(models, "anthropic"), [models[1]]);
  assert.equal(modelIdentifier({ id: "", puterId: "provider/model" }), "provider/model");
  assert.equal(modelIdentifier({ name: "missing id" }), null);
  assert.equal(modelLabel({ id: "provider/model" }), "provider/model");
});

test("missing model metadata differs from zero and explicit tool-call support", () => {
  assert.equal(metadataValue(undefined), "Not provided");
  assert.equal(metadataValue(null), "Not provided");
  assert.equal(metadataValue(0), "0");
  assert.equal(metadataValue(false), "false");
  assert.equal(metadataValue([]), "Not provided");
  assert.equal(toolCallingStatus(undefined), "Not provided");
  assert.equal(toolCallingStatus(false), "Not supported");
  assert.equal(toolCallingStatus(true), "Supported");
});

test("selected provider and model persist, while storage failures remain non-fatal", () => {
  const values = new Map();
  const storage = {
    getItem: (key) => values.get(key) ?? null,
    setItem: (key, value) => values.set(key, value),
  };

  assert.equal(writeModelSelection(storage, "provider", "provider/model"), true);
  assert.deepEqual(readModelSelection(storage), { provider: "provider", model: "provider/model" });

  const unavailableStorage = {
    getItem() {
      throw new Error("storage disabled");
    },
    setItem() {
      throw new Error("storage disabled");
    },
  };
  assert.deepEqual(readModelSelection(unavailableStorage), { provider: null, model: null });
  assert.equal(writeModelSelection(unavailableStorage, "provider", "model"), false);
});
