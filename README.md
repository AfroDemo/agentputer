# Kinu

AI Development Workspace

Kinu is an experimental, local-first workspace for evaluating coding models through Puter.js. It provides controlled project inspection and proposed file changes that remain unapplied until explicitly approved in the local UI. It does not run commands.

## Product identity

The product is **Kinu**. Puter.js remains a technology dependency, not the product name: it provides browser-side authentication and AI provider/model access (chat, tool calling, model discovery). Kinu is the local FastAPI backend plus the browser dashboard that confines Puter.js-driven AI tool activity to an explicitly selected local project behind an explicit user approval gate. Puter credentials are handled by the official SDK and are never stored by this application.

## Architecture

- FastAPI serves the dashboard and local project, filesystem, change-review, tool-execution, conversation, and request-history endpoints.
- The browser loads the official Puter.js SDK and sends chat requests directly to Puter. Puter handles authentication and its User-Pays flow; the backend never receives or stores Puter credentials.
- When Puter streams a function call, the browser sends its name and arguments to a local endpoint. Read tools execute within the selected project. File-editing tools create persisted proposals; the model waits while the user reviews and approves or rejects each operation, then receives the actual result.
- SQLite stores request metadata, project selection, conversations, ordered message history, and change proposals with per-operation status and audit events.
- Model requests and requested source-file contents are sent from the browser to Puter. Select only repositories and files you are comfortable sharing with the selected model/provider.

## Prerequisites

- Python 3.12 or newer
- Node.js for the optional JavaScript agent-loop tests
- Internet access for the Puter.js SDK and Puter services

## Installation

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
```

On Windows, activate the environment with `.venv\Scripts\activate`.

## Startup and authentication

```bash
python -m app
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The bundled launcher binds to `127.0.0.1` only. Do not expose it through a public interface or reverse proxy.

Select **Sign in with Puter** in the dashboard. The official SDK opens Puter's browser sign-in flow. The app does not ask for API keys or auth tokens. Allow pop-ups for localhost if the browser blocks sign-in. AI usage follows Puter's User-Pays model and is charged to the signed-in user's account according to Puter's terms and allowance.

## Select and inspect a project

Choose **Browse…** in the **Project** panel to open the native folder chooser, or enter an absolute path and choose **Open project**. On Linux, the native chooser uses `zenity`; if it is unavailable, the path field remains available. Paths beginning with `~` are supported. The backend validates that the directory exists and is readable, then remembers the canonical path locally so it can restore the project at the next startup. Switching projects does not transfer or delete conversations; use the conversation sidebar to reopen one associated with another project.

Use the expandable **Explorer** tree to browse directories and preview UTF-8 text files. **Search project** supports literal case-sensitive or case-insensitive matches in filenames, contents, or both, with optional comma-separated extensions such as `.py, .js`. Search results include relative paths and content line numbers.

## Available AI tools

The browser provides these function definitions to Puter.js, and the local backend validates and executes each requested operation:

- `list_directory` — list files and subdirectories with type and size metadata.
- `read_file` — read a UTF-8 text file, optionally selecting a line range.
- `search_files` — search literal text in names and/or contents, with case and extension filters.
- `get_project_structure` — retrieve a bounded project tree.
- `get_file_info` — inspect file type and size without returning its contents.
- `create_file` — propose creating a new UTF-8 file.
- `edit_file` — propose replacing an existing UTF-8 file.
- `apply_patch` — propose a unified-diff patch to an existing file.
- `delete_file` — propose deleting an existing UTF-8 file.

Read tool requests execute sequentially in a bounded streaming loop. Editing requests pause the agent and open a review proposal; a local user must approve or reject them before the model receives the tool result. There is no terminal or Git execution endpoint.

Use **Copy response** on an assistant message to copy its response text to the clipboard.

## Reviewing proposed file changes

The agent can request four editing tools: `create_file`, `edit_file`, `apply_patch`, and `delete_file`. These tools never modify the project directly. The backend validates each request and stores a proposal with a diff, original/proposed content and hashes, validation result, and operation history. The UI displays the proposal in **Review proposed changes**.

Review each operation and choose **Apply** or **Reject**; **Approve all** is available only when every operation in the proposal passed validation and is still awaiting review. Application rechecks the original file state before writing. Changes use atomic file operations, preserve existing file mode where possible, and attempt to roll back a failed batch. The **Change history** panel retains outcomes and allows undo of an applied operation only when the file still matches the expected post-change content. Conflicting edits are not overwritten.

Interrupting a request leaves its pending proposals available for review. The waiting model request is not resumed automatically after a page reload; reopen the conversation and review the saved proposal history. Approval and undo require a same-origin browser action. The AI tool interface has no approval or apply function.

## Conversations and local persistence

Conversations are stored in the existing SQLite database in the application data directory. The schema contains `conversations` records (UUID, title, associated project, provider/model, status, and timestamps) and ordered `conversation_messages` records (role, content, tool-call data, full message payload, completion state, and response provider/model). Foreign keys cascade message deletion only when its conversation is deleted. Database initialization adds the conversation tables and indexes without dropping experiment history or project settings.

The sidebar lists conversations across previously selected projects. Create, reopen, rename, delete, or collapse the list from the dashboard. New conversation titles are generated from the first user message and can be changed manually. The active conversation is restored on startup; opening a conversation restores its project and provider/model selection when available. Conversation history remains available if its project directory is missing, but project tools cannot access that unavailable directory.

User messages and system context are saved before a request is sent. Completed assistant messages and tool results are saved as the agent loop proceeds, and streamed assistant text is periodically saved so an interrupted request can be recovered. A request still marked running when reopened is labeled interrupted; unanswered tool calls receive an error result so the saved history remains structurally valid for a subsequent turn. Stable message IDs prevent duplicate inserts when a save is retried.

Prompts, responses, system context, tool results, and proposed file contents are persisted locally. The proposal database retains original and proposed text so users can review changes and undo them; for a proposed deletion it retains the original file text. These contents are sent to Puter only when the user explicitly sends a chat request; project file contents are not independently indexed. Puter credentials are handled by the official SDK and are never stored by this application. Protect the local database as it may contain private conversation content and project source code.

## Filesystem security boundaries

- Every filesystem tool uses only the currently selected project root and project-relative paths; absolute paths, `..` segments, and symbolic-link traversal are rejected. Directory listings omit symbolic links, including links that point back inside the project.
- `.git`, `.env` and `.env.*`, common cloud/config credential files, private-key formats and names, `node_modules`, `vendor`, virtual environments, and Python cache directories are excluded by default.
- Add comma-separated glob patterns with `PUTER_LAB_EXCLUDE`. Custom patterns add to the mandatory defaults; they cannot re-enable excluded paths.
- Files must be regular UTF-8 text files and are limited to 256 KiB by default. Set `PUTER_LAB_MAX_FILE_SIZE` to a stricter value between 1 KiB and 256 KiB.
- Search results, directory listings, project structure, tool-result sizes, and the agent's tool-call rounds are bounded.
- The coding lab's own source tree and application data directory cannot be edited through project tools.
- Edit proposals are checked for UTF-8 text, file-size limits, exclusions, path traversal, and symlink escapes. Applying a proposal verifies the file has not changed since review; undo verifies it still matches the applied change.
- Approval, rejection, and undo are restricted to same-origin browser requests. The backend has no CORS policy and uses a localhost-only launcher.

The selected project is exposed only to this local application's browser session and its named tools. However, file contents requested by the model are sent to Puter, so inspect the default exclusions and your repository before using it.

## Dynamic model catalogue

The dashboard discovers providers with the official `puter.ai.listModelProviders()` API, then loads models for the selected provider with `puter.ai.listModels(provider)`. Provider and model identifiers and names come from Puter; the application does not maintain a hardcoded model list. Use the provider selector to filter, search by name or identifier, and choose a model.

The catalogue displays context window, maximum output tokens, pricing, modalities, and tool-calling support only when Puter supplies those fields. Missing values are shown as **Not provided**; `tool_call: false` is shown as unsupported rather than being treated as missing. Select **R** to manually refresh the provider and model data. Results are cached in the page for 60 seconds to avoid repeated requests.

The selected provider and model identifier are stored in browser local storage. This preference is separate from the SQLite experiment history. The backend accepts syntactically valid model identifiers in request metadata because its catalogue is discovered in the browser; this does not authenticate or validate a model with Puter.

The app requests streaming chat responses and displays token usage when provided by the stream. Provider/model availability, tool-calling behavior, pricing fields, and response metadata can vary. A model's presence in the catalogue does not guarantee that chat or function calling will work for the current account.

## Data locations

- Experiment history, project settings, and conversation history: `~/.puter-ai-coding-lab/experiments.sqlite3`
- Override the data directory with `PUTER_LAB_DATA_DIR`.

The database stores project paths, request metadata, prompts, responses, system messages, tool results, and original/proposed text for reviewed changes, but not Puter credentials or independent copies of project files.

## Tests

```bash
python -m pytest
node --test tests/*.test.mjs
```

Python tests cover project selection, filesystem access, search, exclusions, confinement, limits, request history, conversation migration and persistence, change proposal validation, approval, rollback, undo, and tool endpoints. Node tests cover the catalogue with injected Puter APIs and the browser agent loop with mocked stream chunks; they do not prove an external Puter request succeeded.

## Limitations

- Real Puter authentication, model availability, and end-to-end tool calling require an authenticated browser session with network access. Automated tests do not simulate the external service.
- Real browser refresh and external Puter authentication/model/tool behavior require a local browser session; automated tests cover backend persistence and mock the agent stream.
- Binary files, symlinks, excluded paths, files over the size limit, and directories beyond the configured result caps are not available to the model.
- Approval waits are browser-session state. A pending proposal survives interruption, but a live Puter request cannot be resumed automatically.
- Terminal execution, Git operations, and autonomous execution beyond the bounded tool loop are out of scope.
