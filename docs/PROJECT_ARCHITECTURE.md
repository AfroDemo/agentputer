# PROJECT_ARCHITECTURE.md

**Project:** Kinu — AI Development Workspace  
**Version:** 0.1.0  
**Document status:** Complete (investigation only; no implementation changes made in this pass)  
**Investigation date:** 2026-12-22  
**Repository:** `/media/afrodemoz/Zengwe/products/AI/agents/puterjs`  
**Branch:** `main`  
**HEAD:** `f83121c384dcb227ed779bac678e792f61b02636`

---

## 1. Project Overview

Kinu is an experimental, local-first workspace for evaluating coding models through Puter.js. It provides controlled project inspection and proposed file changes that remain unapplied until explicitly approved in the local UI. It does not run commands (no terminal, no Git execution).

Product identity: **Kinu** is the local FastAPI backend plus the browser dashboard. Puter.js remains a technology dependency, not the product name — it provides browser-side authentication and AI provider/model access (chat, tool calling, model discovery). Puter credentials are handled by the official SDK and are never stored by the application.

Core value proposition: an AI coding assistant can read a selected local project and propose edits, but nothing touches disk until the user explicitly approves each operation through a same-origin browser action.

## 2. Technology Stack

| Layer | Technology | Purpose |
|-------|-----------|---------|
| Backend framework | FastAPI (`fastapi>=0.115,<1`) | HTTP API, request validation, static file serving |
| ASGI server | uvicorn (`uvicorn>=0.34,<1`) | Runs `app.main:app` on `127.0.0.1:8000` |
| Database | SQLite 3 (stdlib `sqlite3`) | Conversations, messages, change proposals, request history, project settings |
| Data validation | Pydantic v2 (stdlib via FastAPI) | Request/response schemas, `extra="forbid"`, field constraints |
| Frontend language | Vanilla JavaScript (ES modules) | No framework (React/Vue explicitly rejected) |
| Frontend styling | Custom CSS (no framework) | Hairline borders, surface tints, green accent, compact typography |
| Auth / AI access | Puter.js SDK (`https://js.puter.com/v2/`) | Browser sign-in, model discovery, chat streaming, tool calling |
| Native folder chooser | `zenity` (subprocess, optional) | `--file-selection --directory`; manual path entry as fallback |
| Testing (backend) | pytest + httpx (`fastapi.testclient.TestClient`) | Python tests under `tests/*.py` |
| Testing (frontend) | Node `node:test` + `node:assert/strict` | JS tests under `tests/*.test.mjs` |
| Packaging | setuptools / pyproject.toml | `puter-ai-coding-lab`, Python >= 3.12 |

Runtime data location: `~/.puter-ai-coding-lab/experiments.sqlite3` (overridable via `PUTER_LAB_DATA_DIR`).

## 3. Complete Project Directory Structure

```
puterjs/                              # repository root
├── app/                              # Python package (FastAPI application)
│   ├── __init__.py                   # package marker ("Kinu application package")
│   ├── __main__.py                   # entry point: uvicorn.run("app.main:app", 127.0.0.1:8000)
│   ├── config.py                     # database_path(), maximum_file_size() from env vars
│   ├── database.py                   # SQLite schema + all persistence functions (1024 lines)
│   ├── filesystem.py                 # ProjectFilesystem: read-only tools + propose/apply/undo (1032 lines)
│   └── main.py                       # FastAPI app factory + all /api/* routes (997 lines)
├── app/static/                       # served at /static
│   ├── index.html                    # single-page dashboard shell
│   ├── app.js                        # frontend controller: render, API client, agent loop wiring (1779 lines)
│   ├── agent.mjs                     # runAgentTurn: bounded Puter.js tool-calling loop (403 lines)
│   ├── catalogue.mjs                 # Puter.js provider/model discovery with caching (128 lines)
│   ├── styles.css                    # all visual design (1353 lines)
│   └── logo.png                      # brand mark
├── assets/                           # logo-full.jpeg, logo.png (branding)
├── tests/
│   ├── test_app.py                   # backend: health, requests, project picker, validation
│   ├── test_conversations.py         # backend: conversations, messages, status recovery
│   ├── test_change_proposals.py      # backend: change proposal lifecycle, approval, undo, rollback
│   ├── test_filesystem.py            # backend: tool endpoints, exclusions, confinement, limits
│   ├── test_file_changes.py          # backend: ProjectFilesystem propose/apply/undo/rollback
│   ├── agent.test.mjs                # frontend: runAgentTurn with mocked Puter stream
│   └── catalogue.test.mjs            # frontend: catalogue discovery/caching/filtering
├── docs/
│   ├── audit/                        # Phase 4 & Phase 5 threat-model & execution-isolation reports
│   └── implementation/               # Phase 1 workspace redesign record
├── docs/audit/17325321Dec2026_phase5-execution-isolation-plan.md  # Path A / Option D decision + plan
├── pyproject.toml                    # packaging, test deps, pytest config
├── requirements.txt                  # runtime + test dependencies
├── README.md                         # product docs, usage, security boundaries, limitations
└── .gitignore
```

## 4. Frontend Architecture

### 4.1 Page structure (`app/static/index.html`)
A single HTML shell served at `/`. Frameless flat layout with CSS grid:
- `shell-header` — brand mark ("Kinu"), session title, sidebar toggle, sign-in button
- `shell-sidebar` (left, collapsible with Ctrl+B) — project picker, new conversation, session list, file tree (Explorer), search, file preview, change history
- `shell-body` (center/right) — workspace with transcript, change-review dock, composer (message input + inline model picker + Send/Stop), model-details panel, request-status strip
- `history-panel` (right) — request history

### 4.2 Component hierarchy
- Header (brand, session title, auth, sidebar toggle)
- Sidebar sections: project, conversations, file explorer, search, preview, change history
- Workspace: transcript (messages + tool rows), change-review dock, composer, model details, request status
- History panel (right sidebar)

### 4.3 Styling approach
Custom CSS in `app/static/styles.css` (~420 lines). Theme system with CSS custom properties: `:root` holds dark tokens, `[data-theme="light"]` holds light tokens, and `[data-theme="system"]` defers to `prefers-color-scheme` via a media query. Theme is applied to `<html>` and persisted in localStorage under `kinu.theme` (values: `dark`, `light`, `system`); an inline script in `<head>` sets `data-theme` before first paint to avoid flash. The header has a theme toggle cycling dark → light → system. Hairline `1px` borders, subtle surface tints, compact typography (13px base), monospace for code/diffs. Reusable empty-state and model-popover patterns share tokens throughout.

### 4.4 Routing
Client-side has no router. The browser loads `index.html`; navigation is API-driven (conversation IDs in URL are not used — conversations are opened by clicking sidebar entries which call JS functions directly). Backend routes are all under `/api/*` plus `/` and `/static/*`.

### 4.5 UI state management
All state lives in a single `state` module-level object in `app/static/app.js`:
- `models`, `providers`, `catalogue`, `catalogueLoading`
- `conversations`, `conversation`, `conversationId`, `messages`
- `project`, `controller` (AbortController for in-flight request)
- `progressTimer`, `progressPending`, `progressRevision`, `progressError`
- `toolActivities` (Map of tool_call_id -> DOM row)
- `changeProposals` (Map of proposal_id -> data), `proposalSummaries`, `proposalWaiters` (Map of proposal_id -> {resolve, signal, abortHandler})
- `pendingChangeActions` (Set of action keys), `sidebarCollapsed`

### 4.6 API integration
All backend calls go through `jsonRequest(url, options)` — a thin `fetch` wrapper that parses JSON and throws on non-ok responses. Base URL is relative (same-origin), so no CORS. The Puter.js SDK is loaded via `<script defer src="https://js.puter.com/v2/">` and exposes `window.puter.ai.chat(...)`, `window.puter.ai.listModelProviders()`, `window.puter.ai.listModels()`, `window.puter.auth.signIn()`.

### 4.7 Loading / error / empty states
- `error-banner` (role="alert") for runtime errors
- `conversation-status` for "interrupted" / "A request is in progress…"
- `empty-transcript` when no messages
- `catalogue-status` for model discovery progress
- `request-duration`, `token-usage` strips
- `session-empty`, `history-empty` list placeholders

### 4.8 Form validation
HTML5 `required` on message input; backend Pydantic models enforce all server-side constraints (field lengths, patterns, `extra="forbid"`).

### 4.9 Frontend build process
None. ES modules loaded directly by the browser via `<script type="module" src="/static/app.js">`. No bundler, transpiler, or build step.

## 5. Backend Architecture

### 5.1 Application factory (`app/main.py:create_app`)
`create_app(db_path=None)` builds the FastAPI instance, initializes the database in the lifespan context, mounts `/static`, adds `TrustedHostMiddleware` (localhost/127.0.0.1 only), registers a same-origin-write enforcement middleware, and defines all `/api/*` route handlers as closures over `application.state.db_path` and a module-level `change_apply_lock` (`threading.RLock()`).

A module-level `app = create_app()` instance is created at import time (used by uvicorn via `app.main:app`).

### 5.2 Route registration
All routes are registered imperatively inside `create_app` using `@application.get/post/put/patch/delete` decorators. There is no separate router module or APIRouter.

### 5.3 Request/response structures
All request bodies are Pydantic BaseModels with `model_config = ConfigDict(extra="forbid")`:
- `RequestLog` — `/api/requests` (request_id, model, duration_ms, success, prompt_chars, response_chars, error_code)
- `ProjectSelection` — `/api/project` (path)
- `ProjectSearch` — `/api/project/search` (query, search_in, case_sensitive, extensions)
- `ToolExecution` — `/api/tools/execute` (project_id UUID, name, arguments dict max 20 keys)
- `ConversationCreate` / `ConversationUpdate` / `ConversationMessageWrite` / `ConversationStatusUpdate`
- `EditToolCall` — change proposal operation (tool_call_id, name Literal[4 change tools], arguments dict max 8 keys)
- `ChangeProposalCreate` — project_id, conversation_id, operations list (1-8, unique call IDs, <= 1,000,000 chars)

Responses are plain dicts returned by FastAPI (auto-JSON serialized).

### 5.4 Authentication
No application-level authentication. Authorization is via:
- `TrustedHostMiddleware` restricting `Host` header to localhost/127.0.0.1
- `enforce_same_origin_for_writes` middleware rejecting POST/PUT/PATCH/DELETE with a mismatched `Origin` header
- `require_browser_action()` helper used by change-approve/reject/undo/propose endpoints to require same-origin `Origin` header
- Puter.js SDK handles user sign-in in the browser; backend never sees credentials

### 5.5 Database interactions
All DB access goes through `app/database.py` functions using `sqlite3.connect` with `PRAGMA foreign_keys = ON`, `row_factory = sqlite3.Row`. Writes use `BEGIN IMMEDIATE` transactions. `user_version = 2` schema migration marker.

### 5.6 Error handling
- `FileToolError(code, message)` for filesystem issues — mapped to HTTP 400 (or 413 for `file_too_large`)
- `ProjectError` for project selection issues — mapped to HTTP 422/409
- `HTTPException` raised directly in route handlers for 403/404/409/503
- SQLite `IntegrityError` on duplicate request_id → HTTP 409

### 5.7 Validation
Pydantic models on all request bodies; `extra="forbid"` rejects unknown fields. `ProjectFilesystem` uses Pydantic argument sub-models (strict, extra="forbid") per tool. Path validation rejects absolute paths, `..`, symlinks (`O_NOFOLLOW`), traversal.

### 5.8 Business logic
- `ProjectFilesystem` (filesystem.py) — all file operations: read-only tools (list, read, search, structure, info) and change proposals (create/edit/patch/delete) with atomic apply and undo
- `database.py` — conversation/message CRUD, change proposal lifecycle, change events audit log
- `main.py` — request orchestration, project scoping, same-origin enforcement, change apply locking

### 5.9 File handling
Atomic writes via temp file + `os.link` (create) / `os.replace` (edit), `fsync`, mode/mtime preservation. Deletion verifies hash before unlink. Undo restores original content/hash/mode/mtime. Batch apply rolls back all prior changes on failure.

### 5.10 Background processes
None. Pure request/response; no background workers, queues, or schedulers.

### 5.11 Security practices
- Localhost-only binding (`127.0.0.1`), documented as "do not expose through public interface or reverse proxy"
- TrustedHostMiddleware, same-origin write enforcement
- Path traversal/symlink rejection, excluded paths (`.git`, `.env`, credentials, `node_modules`, venvs, etc.)
- Max file size 256 KiB (configurable 1 KiB–256 KiB)
- Protected paths: app source tree and database directory cannot be edited via project tools
- No CORS policy (same-origin only by design)
- Puter credentials never stored by the backend

## 6. Database Architecture

Single SQLite file at `~/.puter-ai-coding-lab/experiments.sqlite3` (or `PUTER_LAB_DATA_DIR`). `PRAGMA user_version = 2`.

### Tables

| Table | Purpose |
|-------|---------|
| `request_history` | AI request metadata (request_id, model, duration, success, chars, error_code) — no prompt/response content |
| `app_settings` | Key/value store: selected project id/path/name, last active conversation ID |
| `conversations` | id, title, project_path, project_name, provider_id, model_id, status (idle/running/interrupted), timestamps |
| `conversation_messages` | Ordered messages (system/user/assistant/tool), content, tool_calls_json, tool_call_id, message_json, complete flag, revision, provider/model |
| `change_proposals` | id, conversation_id, project_path, title, status (proposed/approved/rejected/applied/failed/rolled_back), timestamps |
| `change_operations` | id, proposal_id, tool_call_id, sequence, operation (create_file/edit_file/apply_patch/delete_file), path, absolute_path, status, hashes, diff, line counts, result_json, error, timestamps |
| `change_events` | Audit log: proposal_id, operation_id, event_type, actor, details_json, created_at |

### Relationships (foreign keys with ON DELETE CASCADE)
- `conversation_messages.conversation_id` → `conversations.id`
- `change_proposals.conversation_id` → `conversations.id`
- `change_operations.proposal_id` → `change_proposals.id`
- `change_operations.tool_call_id` references message tool calls (logical, not FK)
- `change_events.proposal_id` → `change_proposals.id`; `change_events.operation_id` → `change_operations.id`

### Indexes
`idx_conversations_project_activity`, `idx_conversation_messages_sequence`, `idx_change_proposals_project`, `idx_change_operations_proposal`, `idx_change_events_proposal`.

## 7. API Architecture

All endpoints are under `/api`. No versioning prefix. Content-Type: `application/json`.

### Endpoint reference

| Method | Path | Handler (main.py) | Purpose | Auth/Origin requirement |
|--------|------|-------------------|---------|------------------------|
| GET | `/api/health` | `health` | Health check | None |
| GET | `/api/project` | `current_project` | Get selected project + availability | None |
| POST | `/api/project` | `select_project` | Select/validate project directory | Same-origin (middleware) |
| POST | `/api/project/pick` | `pick_project_directory` | Open native folder chooser (zenity) | None |
| GET | `/api/conversations` | `conversations` | List conversations + active ID | None |
| POST | `/api/conversations` | `new_conversation` | Create conversation | Same-origin |
| GET | `/api/conversations/active` | `active_conversation` | Get active conversation | None |
| GET | `/api/conversations/{id}` | `open_conversation` | Get conversation + messages | None |
| PATCH | `/api/conversations/{id}` | `update_conversation` | Rename and/or update provider/model | Same-origin |
| DELETE | `/api/conversations/{id}` | `remove_conversation` | Delete conversation | Same-origin |
| PUT | `/api/conversations/{id}/status` | `set_conversation_status` | Update conversation status | Same-origin |
| PUT | `/api/conversations/{id}/messages` | `save_conversation_message` | Persist a message (partial/full) | Same-origin |
| POST | `/api/change-proposals` | `propose_project_changes` | Create a change proposal from tool calls | Same-origin (`require_browser_action`) |
| GET | `/api/change-proposals` | `change_proposal_history` | List proposals (optionally filtered) | None |
| GET | `/api/change-proposals/{id}` | `change_proposal_details` | Get proposal + operations + events | None |
| POST | `/api/change-proposals/{id}/approve` | `approve_all_changes` | Approve all operations in a proposal | Same-origin |
| POST | `/api/change-proposals/{id}/operations/{op_id}/approve` | `approve_one_change` | Approve a single operation | Same-origin |
| POST | `/api/change-proposals/{id}/operations/{op_id}/reject` | `reject_one_change` | Reject an operation | Same-origin |
| POST | `/api/change-proposals/{id}/operations/{op_id}/undo` | `undo_project_change` | Undo an applied operation | Same-origin |
| GET | `/api/project/tree` | `project_directory` | List directory entries | Same-origin (via `selected_project`) |
| GET | `/api/project/file` | `project_file` | Read a file | Same-origin |
| POST | `/api/project/search` | `project_search` | Search files | Same-origin |
| POST | `/api/tools/execute` | `execute_tool` | Execute a read-only filesystem tool | Same-origin (via `selected_project`) |
| POST | `/api/requests` | `record_request` | Record AI request metadata | Same-origin |
| GET | `/api/requests` | `request_history` | List recent requests | None |
| GET | `/` | `dashboard` | Serve index.html | None |
| GET | `/static/{path}` | StaticFiles | Serve frontend assets | None |

### Key backend helper functions
- `selected_project(request, expected_id)` — resolves the selected project, validates it's still accessible, returns `(project, ProjectFilesystem)`; enforces project ID match when `expected_id` given
- `filesystem_for_root(root)` — constructs `ProjectFilesystem` with exclusions, max file size, protected paths (app source tree + DB directory)
- `require_browser_action(request)` — enforces same-origin `Origin` header for state-changing browser actions
- `proposal_filesystem(request, proposal)` — validates a proposal's project matches the currently selected project
- `load_proposal(proposal_id, request)` — fetches a proposal or 404
- `apply_proposal_operations(request, proposal_id, operation_ids)` — core apply logic with `change_apply_lock`, approval transition, hash re-verification, atomic apply, rollback on failure, audit persistence

## 8. Authentication and Authorization Flow

There is no application auth. The flow is:

1. User opens `http://127.0.0.1:8000/`. Dashboard loads.
2. User clicks "Sign in" → `window.puter.auth.signIn()` opens Puter's browser sign-in popup. Backend never sees credentials.
3. User selects a project directory (native chooser via zenity, or manual path). Backend validates existence/readability and persists project id/path/name in `app_settings`.
4. User creates a conversation (provider + model from Puter catalogue).
5. User sends a message. Frontend calls Puter `puter.ai.chat()` directly in the browser. Puter handles auth and model access.
6. When Puter streams tool calls, frontend sends tool name+arguments to local `/api/tools/execute` (read tools) or `/api/change-proposals` (edit tools). These require same-origin `Origin` and a valid selected project.
7. Change approvals/rejections/undos require same-origin `Origin` (`require_browser_action`).

Authorization boundaries:
- Backend ↔ browser: same-origin only (TrustedHost + Origin middleware)
- Browser ↔ Puter.js: handled by SDK, credentials never touch the backend
- No user accounts, no sessions, no tokens stored server-side

## 9. Backend-to-Frontend Request Lifecycle

### Chat / agent turn flow

```
User Action
    ↓
app.js: sendMessage() — persists user message, renders user + empty assistant bubble
    ↓
app.js calls agent.mjs: runAgentTurn({puter, messages, model, provider, projectId, conversationId, signal, onText, onTool, onProposal, onMessage, ...})
    ↓
agent.mjs loops up to 6 rounds:
    ↓
puter.ai.chat(history, {model, tools: PROJECT_TOOLS, stream: true, signal})  ← browser ↔ Puter.js directly
    ↓
onText(chunk) → streams text into assistant bubble (throttled via requestAnimationFrame)
    ↓
onTool(activity) → renders tool row(s) inside a collapsible tool-group <details>
    ↓
When tool_use chunks arrive:
    ↓
Change tools (create/edit/patch/delete) → onProposal({calls, projectId, conversationId, signal})
    ↓
app.js: proposeChangesFromModel() → POST /api/change-proposals → backend validates each operation via ProjectFilesystem.propose_change → persists proposal → returns proposal data
    ↓
app.js renders proposal in change-review dock; user Approves/Rejects
    ↓
app.js: runChangeAction() → POST /api/change-proposals/{id}/operations/{op_id}/approve (or /reject, /undo)
    ↓
Backend: apply_proposal_operations() → transition to "approved" → ProjectFilesystem.apply_changes() (atomic, hash-verified, rollback on failure) → record_change_application audit → returns updated proposal
    ↓
Frontend: showProposalDetails() → settles proposal waiter → resolves the Map of tool_call_id → result
    ↓
agent.mjs injects tool result messages into history → continues next round or returns final response
    ↓
Read tools (list/read/search/structure/info) → executeProjectTool() → POST /api/tools/execute → ProjectFilesystem.execute_tool() → result returned to model
    ↓
onMessage() → persists completed assistant/tool messages to SQLite
    ↓
app.js: flushAssistantProgress() throttled every 350ms for partial text persistence
    ↓
Final: updateConversationRunStatus("idle"/"interrupted"), recordRequest(), UI updates
```

### Key integration contracts
- `onProposal` returns `Promise<Map<tool_call_id, {ok, status, ...}>>` — agent loop blocks until the map resolves (user decision)
- `executeTool` returns `{ok, result}` or `{ok, false, code, error}`
- Tool result size capped at `MAX_TOOL_RESULT_CHARS = 600,000`
- Conversation char cap `MAX_CONVERSATION_CHARS = 1,000,000`
- Max 6 tool rounds, max 8 tool calls per round

## 10. Feature-by-Feature Workflow

### Project selection
1. User enters path or clicks "Browse…" (zenity subprocess) → `POST /api/project/pick` or `POST /api/project`
2. Backend `validate_project_root()` checks existence, readability, canonical path
3. `save_selected_project()` persists id/path/name in `app_settings`, clears last active conversation
4. Frontend loads tree via `GET /api/project/tree`

### Conversation management
- Create: `POST /api/conversations` (provider_id, model_id) → links to selected project
- Open: `GET /api/conversations/{id}` → restores messages, project, provider/model
- Rename/update model: `PATCH /api/conversations/{id}`
- Delete: `DELETE /api/conversations/{id}` (cascades messages via FK)
- Status: `PUT /api/conversations/{id}/status` (idle/running/interrupted)

### Message persistence
- `PUT /api/conversations/{id}/messages` — upserts by message_id; `complete` flag + `revision` for partial-stream recovery; auto-titles conversation from first user message
- Interrupted conversations: status "running" on reopen → marked "interrupted"; unanswered tool calls get `{"code":"interrupted"}` tool results

### Read-only tool execution
- Model requests `list_directory`/`read_file`/`search_files`/`get_project_structure`/`get_file_info`
- Frontend `POST /api/tools/execute` → `ProjectFilesystem.execute_tool()` → result `{ok, result}` or `{ok, false, code, error}`
- No disk writes; path confinement + exclusions + size limits enforced

### File change proposal (the core approval gate)
- Model requests `create_file`/`edit_file`/`apply_patch`/`delete_file`
- Frontend `POST /api/change-proposals` → backend validates each operation (`propose_change`), records failures as `validation_error`, persists proposal + operations + events
- UI renders proposal in a compact, collapsible change-review dock (toggle shows a one-line summary/status; operations expand on demand via nested `<details>`, diffs open on demand); user Approves/Rejects/Undoes/Approve-all/Reject-all
- Each action → `POST /api/change-proposals/{id}/operations/{op_id}/{action}` (same-origin required)
- Backend `apply_proposal_operations()`: transition proposed→approved, hash re-verify, atomic apply, rollback on failure, audit events
- Undo: hash-verify current state matches applied hash before restoring original
- **Conversation scoping (isolation):** the change-review dock is scoped to the active conversation — `loadChangeReview(conversationId)` calls `GET /api/change-proposals?conversation_id=<id>` and renders only that conversation's proposals; switching/creating a conversation resets the dock (`resetChangeReviewContext`), so a new conversation never shows another conversation's pending dock items. Pending proposals from other conversations remain accessible via a project-wide change-history inbox (`loadChangeInbox`, `GET /api/change-proposals` with no `conversation_id`), which lists pending-first with per-conversation labels and a pending count; clicking a proposal from a non-active conversation opens a read-only inspection panel with a "Switch to …" action instead of mutating the dock. Pure selection/staleness logic lives in `app/static/change-review-isolation.mjs` and is covered by `tests/change-review-isolation.test.mjs`; API-level scoping is covered by `tests/test_change_proposal_isolation.py`. Dock visibility is automatic plus per-conversation manual: the dock stays collapsed when there is no pending work, auto-opens when pending work arrives, collapses again when all pending work resolves, and stores manual Hide/Show per conversation (`changeReviewManual`). A manual hide reopens only when a pending operation ID not present in the hide snapshot arrives (`resolveDockVisibility`, `pendingOperationIds`).

### Request history
- `POST /api/requests` records metadata only (no prompt/response content); `GET /api/requests` lists last 30

### Model catalogue
- Browser-only: `puter.ai.listModelProviders()` / `puter.ai.listModels(provider)`, cached 60s in `catalogue.mjs`; provider/model preference in `localStorage`

## 11. Frontend Component Relationships

```
app.js (single controller, module-level state)
├── renderMessage(role, text) — message articles in transcript
├── updateToolActivity(activity) — tool rows inside collapsible tool-group <details>
├── createTextStreamer(contentEl) — rAF-throttled text streaming
├── renderChangeProposal(proposalData) — change-proposal-group <details> with operations
├── renderChangeReview() — re-renders the conversation-scoped dock and resolves auto/manual visibility
├── renderChangeHistory() — re-renders the project-wide inbox (change-history-list)
├── loadChangeReview(conversationId) — fetch conversation-scoped proposals, reset/recent guards, stale-response discard
├── loadChangeInbox() — fetch project-wide summaries (no conversation_id), update pending badge and inbox
├── onHistoryEntryClick() / showInspection() — inbox click: dock for active conversation, read-only panel otherwise
├── resetChangeReviewContext() — clear dock + recent ids on conversation switch/create
├── proposeChangesFromModel() — POST /api/change-proposals, waits on proposal waiter
├── runChangeAction() — POST approve/reject/undo, re-renders review
├── sendMessage() — orchestrates a full agent turn
├── runAgentTurn() (agent.mjs) — bounded Puter.js tool-calling loop
├── loadProject() / selectProject() — project selection
├── loadConversations() / openConversation() / createConversation() — conversation CRUD
├── loadTree() / populateTree() — file explorer
├── previewFile() — file preview
├── searchProject() — project search
├── loadProviders() / loadModels() — Puter.js catalogue
└── initialize() — startup wiring
```

`agent.mjs` and `catalogue.mjs` are imported ES modules with no shared mutable state with `app.js` beyond function arguments/callbacks. `change-review-isolation.mjs` is a DOM-free helper module (imported by `app.js`, unit-tested under `node --test`) providing conversation-scoped dock selection, stale-response guards, inbox grouping/sorting, pending summarization, and dock visibility resolution (`resolveDockVisibility`) with pending-operation-ID snapshots so a manual hide reopens only on genuinely new pending work.

## 12. Data Models and Relationships

### Frontend `state` object (app.js)
| Field | Type | Purpose |
|-------|------|---------|
| `controller` | AbortController | In-flight request cancellation |
| `toolActivities` | Map<id, DOM element> | Live tool row elements |
| `changeProposals` | Map<id, data> | Proposal data keyed by ID |
| `proposalWaiters` | Map<id, {resolve, signal, abortHandler}> | Blocks agent loop until user decision |
| `pendingChangeActions` | Set<"proposalId:opId" \| "proposalId:all"> | Debounce duplicate apply clicks |
| `progressPending` | {conversationId, id, message, revision, ...} | Throttled partial-message persistence |
| `proposalSummaries` | Array<summary> | Project-wide inbox summaries (no conversation scoping; dock uses `changeProposals`) |
| `contextRevision` | number | Monotonic guard; dock/inbox responses for a superseded conversation are discarded |
| `recentProposalIds` | Set<id> | Proposals acted on in the active conversation that must stay visible after a refetch drops them |
| `changeReviewOpen` | boolean | Effective dock visibility for the active conversation (derived from pending work + manual preference) |
| `changeReviewManual` | Map<conversationId, { open, pendingIds }> | Per-conversation manual visibility; absent = auto. `pendingIds` is the hide snapshot used to reopen only on genuinely new pending work |
| `expandedProposals` / `expandedDiffs` | Set<id> | Session-only `<details>` expansion state |

### Backend Pydantic models (main.py)
- `RequestLog`, `ProjectSelection`, `ProjectSearch`, `ToolExecution`, `ConversationCreate`, `ConversationUpdate`, `ConversationMessageWrite`, `ConversationStatusUpdate`, `EditToolCall`, `ChangeProposalCreate`

### Backend DB models (database.py schema)
- `conversations`, `conversation_messages`, `change_proposals`, `change_operations`, `change_events`, `request_history`, `app_settings` (detailed in section 6)

### ProjectFilesystem operation result (filesystem.py)
`{operation, path, absolute_path, status, validation_error, original_content, proposed_content, original_hash, proposed_hash, original_mode, original_mtime_ns, applied_hash, created_directories, diff, added_lines, removed_lines, result, error}`

## 13. Current Application Functionality

Verified from source and tests:

1. **Project selection** — validate + persist selected directory; native folder chooser (zenity) or manual entry; availability rechecked on each request
2. **Model discovery** — browser-only via Puter.js; provider/model selectors; 60s cache; localStorage preference
3. **Conversation CRUD** — create, open, list, rename, update provider/model, delete, status transitions, interrupted-conversation recovery
4. **Message persistence** — ordered messages with roles system/user/assistant/tool; partial-stream revision upserts; auto-titles; tool-call results stored
5. **Read-only filesystem tools** — `list_directory`, `read_file` (line ranges), `search_files` (content/filename, case, extensions), `get_project_structure` (bounded depth), `get_file_info` — all path-confined, exclusion-filtered, size-limited, symlink-rejected
6. **File change proposals** — `create_file`/`edit_file`/`apply_patch`/`delete_file` produce proposals with diffs/hashes; nothing written until user approval
7. **Change approval/reject/undo** — same-origin browser actions; atomic apply with hash verification; rollback on batch failure; undo refuses if file changed after apply
8. **Request history** — metadata-only logging (no content)
9. **Agent loop** — bounded (6 rounds × 8 calls), streaming text, tool result injection, change-proposal gating, limit reporting
10. **UI** — transcript with message bubbles, collapsible tool groups, inline change-review dock, composer with inline model picker, file explorer tree, file preview, search, change history sidebar, request history panel
11. **Theme system** — light/dark/system via CSS custom properties; persisted in localStorage (`kinu.theme`); applied to `<html>` before first paint via inline script; header toggle cycles dark → light → system
12. **Contextual request history** — visible right-side panel showing recent `/api/requests` entries with model, result status, timestamp, duration, and char counts; toggle button in workspace header
13. **Model metadata popover** — clicking the model selector shows a fixed-position popover with verified catalogue metadata (provider, context, max tokens, modalities, tool calling, description); dismisses on click-outside/Escape/resize
14. **Improved empty states** — consistent `renderEmptyState` pattern (icon, heading, explanation) across transcript, search results, file explorer, conversation list, change history, and request history

## 14. Existing Problems and Technical Debt

### Frontend
| # | Problem | Location | Why it matters | Layer | Status |
|---|---------|----------|----------------|-------|--------|
| F1 | `restoreConversationMessages` could reopen long conversations scrolled to top | `app.js` | Poor UX on conversation reopen | Frontend | Resolved (unconditional scroll-to-bottom after rebuild) |
| F2 | Tool rows rendered as flat permanent `.tool-row` elements directly in transcript; multi-round tool loops create noisy walls of rows | `app.js` | Visual noise during agent thinking | Frontend | Resolved (collapsible `<details class="tool-group">` strips) |
| F3 | No "thinking" indicator before first stream chunk; dead air on tool-heavy turns | `app.js` | Perceived freeze | Frontend | Resolved (`status-line status-line-thinking` pulse indicator) |
| F4 | Forced `scrollTop = scrollHeight` on every update fights users who scrolled up to read | `app.js` | "Fighting the user" feel | Frontend | Resolved (`scrollIfAtBottom()` respects user scroll position) |
| F5 | Change-proposal cards render as full un-collapsed blocks; multi-file edits are noisy | `app.js` + `styles.css` | Visual noise on multi-file edits | Frontend | Resolved (`<details class="change-proposal-group">` collapsible strips) |
| F6 | No bundler/build step; ES modules loaded directly — fine for now but limits future optimization | N/A | Acceptable for local tool | Frontend | Open |

### Backend
| # | Problem | Location | Why it matters | Layer |
|---|---------|----------|----------------|-------|
| B1 | All routes registered imperatively inside `create_app`; no APIRouter separation | `main.py` | Harder to organize as endpoints grow | Backend |
| B2 | No OpenAPI docs (`docs_url=None`, `redoc_url=None`) — intentional for local tool, but limits discoverability | `main.py` | Acceptable for current scope | Backend |
| B3 | No CORS policy (same-origin only) — intentional; would need redesign to support remote frontends | `main.py` | Out of scope for local-first design | Backend |

### Integration
| # | Problem | Location | Why it matters | Layer |
|---|---------|----------|----------------|-------|
| I1 | No integration test between frontend `app.js` and backend routes; frontend tests mock Puter entirely | `tests/` | Regressions in the approval/agent contract would only surface manually | Integration |
| I2 | `agent.mjs` `executeTool` default is `executeProjectTool`; tests inject a mock — production wiring is in `app.js` `onText`/`onTool` callbacks | `app.js` + `agent.mjs` | Contract is implicit, not type-checked | Integration |

### Notes
- No problem was claimed without evidence; all listed above are verified from source.
- The Phase 4/5 audit docs (in `docs/audit/`) identify additional threat-model decisions (Path A execution isolation, Option D disclosure) and a known accepted gap: compromised FastAPI can forge an "approved" signal. These are documented design decisions, not bugs.

## 15. Frontend Improvement Recommendations

Prioritized, small and incremental:
**Phase 1 — Frontend foundation (complete)**

1. Thinking indicator + bottom-aware scroll + rAF-throttled streaming + collapsed tool groups — implemented and committed.
2. Replace the oversized change-review card with a compact collapsible dock (toggle + summary/status, per-operation `<details>`, diffs open on demand, bulk approve/reject) — implemented and uncommitted, pending review.
3. Vanilla JS retained — no framework migration.

**Phase 2 — Frontend features**
1. Dark mode (deferred per phase-1 plan).
2. Contextual request history panel (Phase 2 per plan).
3. Model metadata popover (deferred to Phase 3 per plan).
4. Improved empty states and suggestions.

**Phase 3 — Frontend integration**
1. Add integration tests exercising `app.js` → backend `/api/*` contract (approval flow, tool execution).
2. Verify error-recovery path: failed action handler should reload persisted proposal (noted gap in phase-4 audit).
3. Confirm `runChangeAction` error handler reloads persisted proposal after HTTP 409.
4. Cross-conversation dock isolation: API-level scoping tests (`tests/test_change_proposal_isolation.py`) and helper/staleness tests (`tests/change-review-isolation.test.mjs`) added. A full DOM/E2E harness (jsdom/playwright) remains out of scope, so browser-only refresh/concurrent-switch scenarios still need manual verification.

## 16. Backend Improvement Recommendations

**Phase 4 — Backend improvements (only after frontend is stable)**
1. Consider `APIRouter` organization as endpoints grow beyond ~20 routes.
2. Re-evaluate execution-isolation plan (Phase 5): rootless Podman broker, ticket-gated execution, allowlist — currently documented as a plan, not implemented.
3. Consider adding response-model Pydantic schemas for explicit API contracts.

## 17. Frontend/Backend Integration Recommendations

1. Preserve the existing approval contract exactly: `onProposal` → `Promise<Map<tool_call_id, result>>` → agent loop resumes. Do not change without updating both `agent.mjs` and `app.js`.
2. Preserve same-origin write enforcement (`require_browser_action`, TrustedHostMiddleware) — this is the primary security boundary.
3. Preserve the atomic apply + hash-verify + rollback behavior in `ProjectFilesystem`.
4. Any new frontend feature must not assume terminal/Git execution — explicitly out of scope per README limitations.

## 18. Security and Performance Observations

**Security (verified):**
- Localhost-only binding; TrustedHostMiddleware blocks non-localhost `Host` headers
- Same-origin `Origin` enforcement on all write methods (middleware) and on change actions (`require_browser_action`)
- Path confinement: relative-only paths, `..` rejected, symlinks rejected via `O_NOFOLLOW`
- Excluded paths: `.git`, `.env`, credentials, `node_modules`, venvs, `__pycache__`, etc. (custom exclusions additive only)
- Protected paths: app source tree and database directory cannot be edited via project tools
- Max file size 256 KiB (configurable 1–256 KiB); binary/non-UTF-8 rejected
- Puter credentials never stored server-side
- Request history stores metadata only, no prompt/response content

**Performance:**
- SQLite WAL not enabled (default journal mode); fine for single-user local tool
- Model catalogue cached 60s in-browser
- Text streaming throttled via `requestAnimationFrame` (350ms persistence throttle)
- Tool results capped at 600,000 chars; conversation capped at 1,000,000 chars
- Search bounded: 5,000 files scanned, 100 matches max; structure bounded at 1,000 entries

## 19. Proposed Development Roadmap

| Phase | Focus | Key activities |
|-------|-------|---------------|
| **Phase 1** (complete) | Frontend foundation | Thinking indicator, bottom-aware scroll, rAF streaming, collapsed tool groups; collapsed change-proposal groups; polished UX |
| **Phase 2** (complete) | Frontend features | Dark mode theme system; contextual request history panel; model metadata popover; improved empty states; helper extraction + tests |
| **Phase 3** | Frontend integration | Integration tests for approval/tool contract; error-recovery verification |
| **Phase 4** | Backend | APIRouter organization, execution-isolation broker (Phase 5 plan) if command execution is ever added |
| **Phase 5** | Testing & stabilization | Full frontend/backend integration testing, regression fixes, production-build verification |

Roadmap rule: frontend before backend; no backend changes during frontend phases unless required for integration compatibility.

## 20. Important Files and Their Responsibilities

| File | Responsibility |
|------|----------------|
| `app/__main__.py` | Entry point: `uvicorn.run("app.main:app", 127.0.0.1:8000)` |
| `app/main.py` | FastAPI app factory; all `/api/*` routes; Pydantic schemas; same-origin + trusted-host middleware; change-apply lock |
| `app/database.py` | SQLite schema; conversation/message CRUD; change proposal lifecycle; change-events audit; interrupted-conversation recovery |
| `app/filesystem.py` | `ProjectFilesystem`: read-only tools + propose/apply/undo/rollback; path confinement; exclusions; atomic writes; hash verification |
| `app/config.py` | `database_path()` and `maximum_file_size()` from env vars |
| `app/static/index.html` | Single-page dashboard shell (header, sidebar, workspace, composer, history panel) |
| `app/static/app.js` | Frontend controller: rendering, API client (`jsonRequest`), agent-turn orchestration (`sendMessage`), approval UI, conversation/project/model management, theme system, request history, model metadata popover, empty states |
| `app/static/agent.mjs` | `runAgentTurn`: bounded Puter.js tool-calling loop (6 rounds × 8 calls), streaming text, tool-result injection, proposal gating |
| `app/static/catalogue.mjs` | Puter.js provider/model discovery with per-provider caching, filtering, localStorage selection persistence, theme cycle (`THEME_CYCLE`/`nextTheme`), `modelMetadataRows` |
| `app/static/styles.css` | All visual design: tokens, layout, messages, tool rows, change proposals, composer, sidebar |
| `app/static/change-review-isolation.mjs` | DOM-free helpers: conversation-scoped dock selection, stale-response guards, inbox grouping/sorting, pending summarization, and dock visibility resolution with pending-ID snapshots |
| `tests/test_app.py` | Backend: health, requests, project picker, validation |
| `tests/test_conversations.py` | Backend: conversations, messages, status recovery |
| `tests/test_change_proposals.py` | Backend: change proposal lifecycle, approval, undo, rollback |
| `tests/test_change_proposal_isolation.py` | Backend: cross-conversation scoping, project isolation, approval/reject scoping, persistence (API level) |
| `tests/change-review-isolation.test.mjs` | Frontend: dock selection, stale-switch guard, inbox grouping/sort (node:test) |
| `tests/test_filesystem.py` | Backend: tool endpoints, exclusions, confinement, limits |
| `tests/test_file_changes.py` | Backend: `ProjectFilesystem` propose/apply/undo/rollback |
| `tests/agent.test.mjs` | Frontend: `runAgentTurn` with mocked Puter stream |
| `tests/catalogue.test.mjs` | Frontend: catalogue discovery/caching/filtering |
| `pyproject.toml` | Packaging, test deps, pytest config |
| `requirements.txt` | Runtime + test dependencies |
| `README.md` | Product docs, usage, security boundaries, limitations |
| `docs/audit/17325321Dec2026_phase5-execution-isolation-plan.md` | Phase 4 close-out (Path A execution, Option D disclosure) + Phase 5 implementation plan |

## 21. Things Explicitly NOT in Scope (verified from README)

- Terminal execution, Git operations, autonomous execution beyond the bounded tool loop
- Real-time collaboration, multi-user accounts, remote access
- Dark mode (implemented in Phase 2, not deferred), framework migration (React/Vue rejected)
- CORS / reverse-proxy deployment (localhost-only by design)
- Storing Puter credentials server-side

---

**End of document.** This is the verified baseline architecture. Subsequent frontend work — the collapsible dock redesign (`CHANGE_REVIEW_REDESIGN.md`) and cross-conversation dock isolation (`CHANGE_REVIEW_ISOLATION.md`) — is documented in their own reports; §10/§11/§12/§20 here were updated to reflect the conversation-scoped dock, project-wide inbox, and new helper/test modules. No backend or database migration was introduced for either change.
