# Puter AI Coding Lab

Puter AI Coding Lab is an experimental, local-first workspace for evaluating coding models through Puter.js. Phase 2 adds controlled, read-only access to one explicitly selected local project so the model can answer questions from actual source files. It does not modify files or run commands.

## Architecture

- FastAPI serves the dashboard and the local health, model, project, filesystem, tool-execution, and request-history endpoints.
- The browser loads the official Puter.js SDK and sends chat requests directly to Puter. Puter handles authentication and its User-Pays flow; the backend never receives or stores Puter credentials.
- When Puter streams a function call, the browser sends its name and arguments to the local tool endpoint. The backend validates the operation, confines it to the selected project, and returns the result to the browser. The browser sends the tool result back to Puter and continues the streaming conversation.
- SQLite stores request metadata and the last selected project path. Conversation text and file contents are not saved to SQLite.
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

Enter the absolute path to a local project directory in the **Project** panel and choose **Open project**. Paths beginning with `~` are supported. The backend validates that the directory exists and is readable, then remembers the canonical path locally so it can restore the project at the next startup. Enter another path and open it to switch projects; switching clears the current in-memory conversation.

Use the expandable **Explorer** tree to browse directories and preview UTF-8 text files. **Search project** supports literal case-sensitive or case-insensitive matches in filenames, contents, or both, with optional comma-separated extensions such as `.py, .js`. Search results include relative paths and content line numbers.

## Available AI filesystem tools

The browser provides these function definitions to Puter.js, and the local backend validates and executes each requested operation:

- `list_directory` — list files and subdirectories with type and size metadata.
- `read_file` — read a UTF-8 text file, optionally selecting a line range.
- `search_files` — search literal text in names and/or contents, with case and extension filters.
- `get_project_structure` — retrieve a bounded project tree.
- `get_file_info` — inspect file type and size without returning its contents.

Tool requests are executed sequentially in a bounded streaming loop. Tool activity appears in the conversation. The backend offers no file-writing, terminal, or Git execution endpoint in this phase.

## Filesystem security boundaries

- Every filesystem tool uses only the currently selected project root and project-relative paths; absolute paths, `..` segments, and symbolic-link traversal are rejected. Directory listings omit symbolic links, including links that point back inside the project.
- `.git`, `.env` and `.env.*`, common cloud/config credential files, private-key formats and names, `node_modules`, `vendor`, virtual environments, and Python cache directories are excluded by default.
- Add comma-separated glob patterns with `PUTER_LAB_EXCLUDE`. Custom patterns add to the mandatory defaults; they cannot re-enable excluded paths.
- Files must be regular UTF-8 text files and are limited to 256 KiB by default. Set `PUTER_LAB_MAX_FILE_SIZE` to a stricter value between 1 KiB and 256 KiB.
- Search results, directory listings, project structure, tool-result sizes, and the agent's tool-call rounds are bounded.
- Writes to API endpoints are restricted to same-origin browser requests when an `Origin` header is supplied. The backend has no CORS policy and uses a localhost-only launcher.

The selected project is exposed only to this local application's browser session and its named read-only tools. However, file contents requested by the model are sent to Puter, so inspect the default exclusions and your repository before using it.

## Models

The initial configured model IDs are listed in Puter's [DeepSeek catalogue](https://developer.puter.com/ai/deepseek/):

- DeepSeek V4 Flash — `deepseek/deepseek-v4-flash`
- DeepSeek V4 Pro — `deepseek/deepseek-v4-pro`
- DeepSeek V3.2 — `deepseek/deepseek-v3.2`

Puter's model list API is checked after authentication to display current model names when available. Change the configured list by setting `PUTER_MODEL_IDS` to a comma-separated list of Puter model IDs.

The app requests streaming chat responses and displays token usage when provided by the stream. Provider/model availability, tool-calling behavior, and response metadata can vary.

## Data locations

- Experiment history and last selected project: `~/.puter-ai-coding-lab/experiments.sqlite3`
- Override the data directory with `PUTER_LAB_DATA_DIR`.

The database stores project path and request metadata only, not project contents, prompts, responses, or Puter credentials.

## Tests

```bash
python -m pytest
node --test tests/agent.test.mjs
```

Python tests cover project selection, filesystem access, search, exclusions, confinement, limits, and tool endpoints. The Node tests exercise the browser agent loop with mocked Puter stream chunks; they do not prove an external Puter request succeeded.

## Limitations

- Real Puter authentication, model availability, and end-to-end tool calling require an authenticated browser session with network access. Automated tests do not simulate the external service.
- The project chooser accepts a local path rather than opening a native directory picker.
- Conversations live in browser memory and are lost when the page is reloaded or a different project is selected.
- Binary files, symlinks, excluded paths, files over the size limit, and directories beyond the configured result caps are not available to the model.
- Filesystem modifications, terminal execution, Git operations, approval workflows, and autonomous execution beyond the bounded read-only tool loop are out of scope.
