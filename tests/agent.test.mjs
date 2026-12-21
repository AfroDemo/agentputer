import assert from "node:assert/strict";
import test from "node:test";

import { PROJECT_TOOLS, runAgentTurn } from "../app/static/agent.mjs";

function streamingReply(chunks) {
  return {
    async *[Symbol.asyncIterator]() {
      yield* chunks;
    },
  };
}

function mockPuter(replies) {
  const calls = [];
  return {
    calls,
    puter: {
      ai: {
        async chat(messages, options) {
          calls.push({ messages: structuredClone(messages), options });
          const chunks = replies.shift();
          if (!chunks) throw new Error("No mock response was queued.");
          return streamingReply(chunks);
        },
      },
    },
  };
}

test("the agent invokes multiple filesystem tools and continues to a final response", async () => {
  const toolCalls = [];
  const activities = [];
  const savedMessages = [];
  const progressMessages = [];
  const { puter, calls } = mockPuter([
    [
      { type: "text", text: "I will inspect the project. " },
      { type: "tool_use", id: "call-list", name: "list_directory", input: { path: "" } },
      { type: "tool_use", id: "call-read", name: "read_file", input: { path: "src/main.py" } },
    ],
    [
      { type: "tool_use", id: "call-search", name: "search_files", input: { query: "FastAPI" } },
    ],
    [{ type: "text", text: "The project uses FastAPI." }],
  ]);

  const result = await runAgentTurn({
    puter,
    messages: [{ role: "user", content: "Explain the application architecture." }],
    model: "deepseek/deepseek-v4-flash",
    provider: "deepseek",
    projectId: "project-id",
    executeTool: async (name, args, projectId) => {
      toolCalls.push({ name, args, projectId });
      return { ok: true, result: `output for ${name}` };
    },
    onAssistantProgress: (progress) => progressMessages.push(progress),
    onMessage: async (entry) => savedMessages.push(entry),
    onTool: (activity) => activities.push(activity),
  });

  assert.deepEqual(toolCalls.map(({ name }) => name), [
    "list_directory",
    "read_file",
    "search_files",
  ]);
  assert.ok(toolCalls.every(({ projectId }) => projectId === "project-id"));
  assert.equal(result.toolCallCount, 3);
  assert.equal(result.exhausted, false);
  assert.match(result.responseText, /The project uses FastAPI/);
  assert.deepEqual(calls.map(({ messages }) => messages.at(-1).role), ["user", "tool", "tool"]);
  assert.equal(calls[0].options.stream, true);
  assert.deepEqual(
    calls[0].options.tools.map((tool) => tool.function.name),
    ["list_directory", "read_file", "search_files", "get_project_structure", "get_file_info"],
  );
  assert.equal(activities.filter(({ status }) => status === "running").length, 3);
  assert.deepEqual(savedMessages.map(({ message }) => message.role), [
    "assistant",
    "tool",
    "tool",
    "assistant",
    "tool",
    "assistant",
  ]);
  assert.equal(savedMessages[0].provider_id, "deepseek");
  assert.equal(savedMessages[0].model_id, "deepseek/deepseek-v4-flash");
  assert.ok(progressMessages.length > 0);
});

test("tool errors are sent back to Puter before it generates the final answer", async () => {
  const { puter, calls } = mockPuter([
    [{ type: "tool_use", id: "call-binary", name: "read_file", input: { path: "image.png" } }],
    [{ type: "text", text: "That file is binary, so I skipped its contents." }],
  ]);

  const result = await runAgentTurn({
    puter,
    messages: [{ role: "user", content: "Read the image file." }],
    model: "deepseek/deepseek-v4-flash",
    projectId: "project-id",
    executeTool: async () => ({
      ok: false,
      code: "binary_file",
      error: "Binary files cannot be read.",
    }),
  });

  const toolResult = calls[1].messages.find((message) => message.role === "tool");
  assert.match(toolResult.content, /binary_file/);
  assert.match(result.responseText, /binary/);
  assert.equal(result.exhausted, false);
});

test("malformed and unknown tool requests return errors without local execution", async () => {
  const puterReplies = [
    [{ type: "tool_use", id: "call-unknown", name: "run_shell", input: {} }],
    [{ type: "tool_use", id: "call-malformed", name: "read_file", input: "{" }],
    [{ type: "text", text: "I cannot run shell commands or read malformed arguments." }],
  ];
  const { puter, calls } = mockPuter(puterReplies);
  let executions = 0;

  await runAgentTurn({
    puter,
    messages: [{ role: "user", content: "Try those calls." }],
    model: "deepseek/deepseek-v4-flash",
    projectId: "project-id",
    executeTool: async () => {
      executions += 1;
      return { ok: true };
    },
  });

  const returnedErrors = calls[2].messages
    .filter((message) => message.role === "tool")
    .map((message) => JSON.parse(message.content).code);
  assert.deepEqual(returnedErrors, ["unknown_tool", "invalid_arguments"]);
  assert.equal(executions, 0);
  assert.equal(PROJECT_TOOLS.length, 5);
});

test("the agent stops after its bounded tool-call loop", async () => {
  const replies = Array.from({ length: 6 }, (_, index) => [
    { type: "tool_use", id: `call-${index}`, name: "get_project_structure", input: {} },
  ]);
  const { puter } = mockPuter(replies);
  let limitMessage = "";
  const result = await runAgentTurn({
    puter,
    messages: [{ role: "user", content: "Keep inspecting." }],
    model: "deepseek/deepseek-v4-flash",
    projectId: "project-id",
    executeTool: async () => ({ ok: true, result: {} }),
    onLimitReached: (message) => {
      limitMessage = message;
    },
  });

  assert.equal(result.toolCallCount, 6);
  assert.equal(result.exhausted, true);
  assert.match(limitMessage, /six-round/);
});
