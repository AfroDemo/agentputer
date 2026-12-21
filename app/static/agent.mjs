const MAX_TOOL_ROUNDS = 6;
const MAX_TOOL_CALLS_PER_ROUND = 8;
const MAX_TOOL_RESULT_CHARS = 600_000;
const MAX_CONVERSATION_CHARS = 1_000_000;

export const PROJECT_TOOLS = [
  {
    type: "function",
    function: {
      name: "list_directory",
      description: "List files and subdirectories inside the selected project. The empty path lists the project root.",
      parameters: {
        type: "object",
        properties: { path: { type: "string", description: "Project-relative directory path, or empty for the root." } },
        required: ["path"],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "read_file",
      description: "Read a UTF-8 text file in the selected project. Files over the configured size limit and binary files are rejected. Optional line bounds select a range.",
      parameters: {
        type: "object",
        properties: {
          path: { type: "string", description: "Project-relative file path." },
          start_line: { type: "integer", minimum: 1 },
          end_line: { type: "integer", minimum: 1 },
        },
        required: ["path"],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "search_files",
      description: "Search literal text in project filenames, file contents, or both. Supports case-sensitive or case-insensitive matching and optional extension filters.",
      parameters: {
        type: "object",
        properties: {
          query: { type: "string", minLength: 1, maxLength: 500 },
          search_in: { type: "string", enum: ["both", "content", "filename"] },
          case_sensitive: { type: "boolean" },
          extensions: { type: "array", items: { type: "string" }, maxItems: 20 },
        },
        required: ["query"],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "get_project_structure",
      description: "Get a bounded directory and file tree for the selected project.",
      parameters: {
        type: "object",
        properties: {
          max_depth: { type: "integer", minimum: 1, maximum: 8 },
          include_files: { type: "boolean" },
        },
        required: [],
        additionalProperties: false,
      },
    },
  },
  {
    type: "function",
    function: {
      name: "get_file_info",
      description: "Get the type, size, extension, and MIME type of a file in the selected project without reading its contents.",
      parameters: {
        type: "object",
        properties: { path: { type: "string", description: "Project-relative file path." } },
        required: ["path"],
        additionalProperties: false,
      },
    },
  },
];

const knownTools = new Set(PROJECT_TOOLS.map((tool) => tool.function.name));

function messageSize(messages) {
  return messages.reduce((total, message) => {
    const content = typeof message.content === "string" ? message.content : "";
    const calls = Array.isArray(message.tool_calls)
      ? message.tool_calls.reduce((size, call) => size + (call.function?.arguments?.length || 0), 0)
      : 0;
    return total + content.length + calls;
  }, 0);
}

function parseArguments(input) {
  if (typeof input === "string") {
    try {
      input = JSON.parse(input);
    } catch {
      return null;
    }
  }
  if (!input || typeof input !== "object" || Array.isArray(input)) return null;
  return input;
}

function toolCallFromChunk(chunk) {
  if (typeof chunk.id !== "string" || !chunk.id || typeof chunk.name !== "string" || !chunk.name) {
    throw new Error("Puter returned a malformed filesystem tool call.");
  }
  const args = parseArguments(chunk.input);
  return {
    id: chunk.id,
    name: chunk.name,
    input: args,
    messageCall: {
      id: chunk.id,
      type: "function",
      function: {
        name: chunk.name,
        arguments: JSON.stringify(args ?? {}),
      },
    },
  };
}

export async function executeProjectTool(name, arguments_, projectId, signal) {
  try {
    const response = await fetch("/api/tools/execute", {
      method: "POST",
      headers: { "Content-Type": "application/json" },
      signal,
      body: JSON.stringify({
        project_id: projectId,
        name,
        arguments: arguments_ ?? {},
      }),
    });
    const result = await response.json();
    if (!response.ok) {
      return {
        ok: false,
        code: "local_tool_error",
        error: typeof result.detail === "string" ? result.detail : "Local project tool request was rejected.",
      };
    }
    return result;
  } catch (error) {
    if (signal?.aborted) throw error;
    return {
      ok: false,
      code: "local_tool_unavailable",
      error: "The local project tool could not be reached.",
    };
  }
}

export async function runAgentTurn({
  puter,
  messages,
  model,
  provider,
  projectId,
  signal,
  executeTool = executeProjectTool,
  onText = () => {},
  onAssistantProgress = () => {},
  onMessage = async () => {},
  onTool = () => {},
  onUsage = () => {},
  onLimitReached = () => {},
}) {
  const history = [...messages];
  if (messageSize(history) > MAX_CONVERSATION_CHARS) {
    throw new Error("The conversation reached the 1,000,000 character limit. Start a new conversation to continue.");
  }
  let responseText = "";
  let toolCallCount = 0;

  for (let round = 0; round < MAX_TOOL_ROUNDS; round += 1) {
    const stream = await puter.ai.chat(history, {
      model,
      tools: PROJECT_TOOLS,
      stream: true,
      signal,
    });
    if (!stream || typeof stream[Symbol.asyncIterator] !== "function") {
      throw new Error("Puter returned a non-streaming response for a streaming request.");
    }

    let roundText = "";
    const assistantMessageId = crypto.randomUUID();
    const toolChunks = [];
    for await (const chunk of stream) {
      if (chunk.type === "error") {
        const error = new Error(chunk.message || "The model stream returned an error.");
        error.code = chunk.code;
        throw error;
      }
      if (chunk.type === "text" && typeof chunk.text === "string") {
        roundText += chunk.text;
        responseText += chunk.text;
        onText(chunk.text);
        onAssistantProgress({
          id: assistantMessageId,
          message: { role: "assistant", content: roundText },
        });
      } else if (chunk.type === "tool_use") {
        toolChunks.push(chunk);
      } else if (chunk.type === "usage" && chunk.usageDetails) {
        onUsage(chunk.usageDetails);
      }
    }

    if (toolChunks.length === 0) {
      const message = { role: "assistant", content: roundText };
      history.push(message);
      await onMessage({
        id: assistantMessageId,
        message,
        provider_id: provider,
        model_id: model,
      });
      return { messages: history, responseText, toolCallCount, exhausted: false };
    }
    if (toolChunks.length > MAX_TOOL_CALLS_PER_ROUND) {
      throw new Error("Puter requested too many filesystem tools in one response.");
    }

    const calls = toolChunks.map(toolCallFromChunk);
    const assistantMessage = {
      role: "assistant",
      content: roundText || null,
      tool_calls: calls.map((call) => call.messageCall),
    };
    history.push(assistantMessage);
    await onMessage({
      id: assistantMessageId,
      message: assistantMessage,
      provider_id: provider,
      model_id: model,
    });

    for (const call of calls) {
      toolCallCount += 1;
      const activity = {
        id: call.id,
        name: call.name,
        arguments: call.input,
      };
      onTool({ ...activity, status: "running" });
      let result;
      if (!knownTools.has(call.name)) {
        result = { ok: false, code: "unknown_tool", error: `Unknown filesystem tool: ${call.name}` };
      } else if (!call.input) {
        result = { ok: false, code: "invalid_arguments", error: "Tool arguments must be a JSON object." };
      } else {
        try {
          result = await executeTool(call.name, call.input, projectId, signal);
        } catch (error) {
          if (signal?.aborted) throw error;
          result = { ok: false, code: "local_tool_error", error: "The local filesystem tool failed." };
        }
      }
      let resultContent = JSON.stringify(result);
      if (resultContent.length > MAX_TOOL_RESULT_CHARS) {
        resultContent = JSON.stringify({
          ok: false,
          code: "result_too_large",
          error: "Tool result exceeded the response-size limit.",
        });
        result = JSON.parse(resultContent);
      }
      const toolMessage = { role: "tool", tool_call_id: call.id, content: resultContent };
      history.push(toolMessage);
      await onMessage({ id: crypto.randomUUID(), message: toolMessage });
      onTool({ ...activity, status: result?.ok === false ? "error" : "complete", result });
      if (messageSize(history) > MAX_CONVERSATION_CHARS) {
        onLimitReached("The project context reached the 100,000 character limit. Start a new conversation to continue.");
        return { messages: history, responseText, toolCallCount, exhausted: true };
      }
    }

    if (round === MAX_TOOL_ROUNDS - 1) {
      onLimitReached("The agent reached the six-round tool-call limit. Ask a follow-up to continue.");
      return { messages: history, responseText, toolCallCount, exhausted: true };
    }
  }

  return { messages: history, responseText, toolCallCount, exhausted: true };
}
