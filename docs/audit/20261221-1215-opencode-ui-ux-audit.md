# Puter AI Coding Lab — OpenCode UI/UX Audit

**Date:** 2026-12-21  
**Project:** `/media/afrodemoz/Zengwe/products/AI/agents/puterjs`  
**Reference:** OpenCode (developer-focused coding-agent workspace)  
**Status:** Audit-only investigation. No application source files were modified during this phase. No dependencies were installed or upgraded. No commits were created.

---

## 1. Executive summary

Puter AI Coding Lab is a FastAPI backend + vanilla-JS browser frontend that lets a user inspect a local project through Puter.js-backed AI tool calls, with every file-editing operation held behind an explicit user approval gate. The architecture is sound and the backend API surface is complete and well-typed.

The current UI, however, does not read like a coding-agent workspace. It reads like a multi-panel administrative dashboard: a rigid three-column card layout, boxed "Experiment Workspace" wrapper, tall stacked sidebars (Project / Conversations / Change history / Explorer / Search / Preview / Request history), Provider/Model dropdowns and a large model-metadata card disconnected from the conversation, and heavy change-review cards. Information density is low, navigation requires clicking across several panels, and the composer is separated from status and model controls.

Compared to OpenCode, the main gaps are: (1) no unified center transcript with inline tool-call rows and click-to-inspect diffs, (2) model selection buried in a top control panel rather than inline in the composer, (3) no `/` or `@` command affordances, (4) no keyboard shortcuts (new session, sidebar toggle, search), (5) file explorer and change history stacked as permanent tall cards instead of contextual drawers/tabs, (6) no dark theme, and (7) session-list rows expose always-visible Rename/Delete buttons instead of hover/overflow actions.

No backend changes are required for the highest-value UX improvements; they are frontend-layout and interaction concerns. The approval gates, local persistence, project switching, and all `/api/*` routes should be preserved exactly.

---

## 2. Existing application architecture

**Frontend** (`app/static/`): plain HTML/CSS/ES modules, no framework.
- `index.html` — shell: 3-column `.layout` grid (project panel 280px | workspace | history panel 285px), topbar with status pills, composer at bottom of workspace, separate right history panel.
- `styles.css` — light-only theme, card-based components, green accent, `~1265` lines.
- `app.js` — `~1714` lines: state, API calls (`jsonRequest`), transcript rendering (`renderMessage`), tool-activity rows (`updateToolActivity`), change-proposal cards (`renderChangeProposal`), model catalogue (`loadProviders`/`loadModels`), conversation CRUD, `sendMessage` orchestrating `runAgentTurn`.
- `agent.mjs` — `runAgentTurn` with `MAX_TOOL_ROUNDS=6`, `MAX_TOOL_CALLS_PER_ROUND=8`, streams `puter.ai.chat`, routes change tools through `onProposal` approval, read tools via `executeProjectTool` → `/api/tools/execute`.
- `catalogue.mjs` — provider/model discovery caching (60s TTL), `modelIdentifier`/`modelLabel`, localStorage selection persistence.

**Backend** (`app/`): FastAPI (`main.py`, `~997` lines), SQLite (`database.py`, `~1024` lines), project filesystem (`filesystem.py`, `~1032` lines), config (`config.py`).
- Endpoints: `/api/project`, `/api/project/pick`, `/api/conversations*`, `/api/change-proposals*` (approve/reject/undo per operation + approve-all), `/api/project/tree`, `/api/project/file`, `/api/project/search`, `/api/tools/execute`, `/api/requests`.
- Auth is delegated entirely to Puter.js SDK in the browser; backend never sees credentials. Same-origin write enforcement via `Origin`/`Host` checks.
- All file edits create persisted change proposals; disk writes happen only after same-origin approve. SQLite stores conversations, messages, proposals, audit events, request history.

**Tests:** `pytest` (backend) + `node --test tests/*.test.mjs` (catalogue + agent loop with mocked streams).

---

## 3. Current workspace assessment

### Layout
`index.html:28-233` uses a fixed 3-column grid (`grid-template-columns: 280px minmax(0,1fr) 285px`, `layout:114`). Three boxed cards (`border-radius:16px`, `border:1px`) — project panel, workspace, history panel — each with internal sections. At `<=1180px` the history panel drops below; at `<=720px` it becomes a single column. No collapsible sidebar; no drawer/tab pattern.

### Header / status
`topbar` (`index.html:13-26`, `styles.css:29-38`) holds brand + four status pills (backend, auth, project, sign-in button) + a project path row. Pills are prominent and permanent.

### Model picker
`workspace-heading` (`index.html:143-163`) contains Provider and Model `<select>`s + Refresh. A separate `.model-catalogue` card (`index.html:165-172`) shows identifier, context, pricing, modalities, tool calling (`renderModelDetails`, `app.js:920-936`). This metadata card is large and sits above the transcript, disconnected from the composer.

### Transcript
`.conversation` (`index.html:183-189`, `styles.css:627-636`) renders assistant/user `.message` boxes and `.tool-activity` rows. Empty state is a centered card. Streaming text updates `assistantContent.textContent`. Tool results are compact rows but not grouped by file or given click-to-inspect diffs.

### File operations
Explorer tree (`index.html:103-105`, `app.js:328-401`), search (`index.html:107-129`), preview (`index.html:131-140`) are all permanent tall cards in the left panel. Change history (`index.html:78-91`) and change review (`index.html:176-182`) are separate sections/cards.

### Composer
`#chat-form` (`index.html:191-211`) is a textarea + Send/Stop in `.composer-footer`. No `/` commands, no `@` mentions, no attach button, no agent/mode selector, single primary submit.

### Session list
`conversation-list` (`index.html:72-74`, `app.js:1082-1145`) rows show title + project + time + status, with always-visible Rename (prompt) and Delete (confirm) buttons. No hover/overflow action menu, no single-line density.

### Keyboard / theme
No keyboard shortcuts, no command palette, no dark theme, no theme toggle.

### Observability
Request history is a permanent right panel (`index.html:218-232`) listing model/OK or error/duration. Token usage and duration shown in `.request-status` under the composer.

---

## 4. OpenCode reference assessment

OpenCode (verifiable public interface patterns) is a terminal-first coding-agent workspace characterized by:
- A single center transcript/chat stream with inline tool-call announcements and clickable diffs.
- Minimal shell: compact header, slim status bar, collapsible sidebars/drawers rather than permanent tall cards.
- Model selection inline/near the composer, with a small details popover, not a large metadata card.
- `/` commands and `@` file/symbol mentions in the composer.
- Keyboard-first: new session, search, sidebar toggle, submit/stop bound to keys.
- Tool execution shown as compact rows ("Edited config.go", "Ran go test") with expandable diffs, not heavy approval cards as the default view.
- File changes presented as diffs with clear Accept/Reject inline at the point of change; approval preserved as a hard gate.
- Dark + light themes with restrained accent color.
- Single-line session rows with overflow actions, not always-visible management buttons.

Items I could not verify without live access to OpenCode: exact keyboard shortcut set, precise diff component behavior, whether attachments/images are supported, and the exact session/sync model. These are marked unverified below.

---

## 5. Feature-by-feature comparison

| Area | Current implementation | OpenCode reference | Identified gap | Recommendation | Priority |
|---|---|---|---|---|---|
| Workspace layout | Fixed 3-column boxed cards; tall stacked sidebars | Single center transcript + collapsible sidebar/drawers | Low density, navigation across panels | Frameless shell, collapsible left sidebar, center transcript, right/bottom drawers as tabs | P1 |
| Header/status | 4 permanent pills + project path row | Compact minimal header + status strip | Header cluttered | Move pills into compact status strip/popover; keep session title + context/token indicator | P2 |
| Conversation / sessions | Rows with title+project+time+status + always-visible Rename/Delete | Single-line rows, hover/overflow actions | Cluttered rows, accidental deletes | Single-line rows; Rename/Delete on hover/overflow menu | P2 |
| Composer | Textarea + Send/Stop, no commands | `/` commands, `@` mentions, attach, agent selector, one submit | No command/mention affordances | Unified composer bar with `/`, `@`, `+`, agent mode, primary submit/stop | P1 |
| Model picker | Separate Provider/Model dropdowns + large metadata card above transcript | Inline selector + small details popover | Disconnected from composer, large footprint | Inline model selector in composer bar; "i" popover for full metadata | P1 |
| Tool execution visibility | `.tool-activity` rows, plain text status | Compact rows ("Edited config.go") + click-to-inspect diffs | Diffs hidden in heavy review panel | Inline tool rows with expandable/collapsible diff preview | P1 |
| File edits & approval | Heavy change-proposal cards in dedicated panel | Inline diffs at point of change, Accept/Reject | Approval workflow separated from transcript | Inline approval at change point with Approve/Reject/Diff; keep hard gate | P1 |
| File explorer | Permanent tall tree card in left panel | Contextual drawer/tab | Consumes vertical space | Move Explorer into toggleable right drawer tab | P2 |
| Change history | Permanent section card in left panel | Drawer tab | Same as above | Combine Explorer + Change history into drawer tabs | P2 |
| Request history | Permanent right panel | Contextual activity/history | Permanent panel low value | Make contextual / move to drawer or status strip | P3 |
| Keyboard shortcuts | None | New session, search, sidebar toggle, submit/stop | Mouse-only | Add `N`, `/`, `?`, sidebar toggle, Enter/Ctrl+Enter submit, Esc stop | P1 |
| Themes | Light only, fixed green | Dark + light, restrained accent | No dark mode | Add dark/light theme toggle, semantic accents | P2 |
| Responsive | Breakpoints at 1180/720/480, single column | Collapsible overlays on mobile | Sidebars stack poorly | Sidebar/drawers as overlays below ~900px | P2 |

---

## 6. UX problems and usability gaps

**P0 — workflow-critical**
1. **No inline approval context.** File edits land in a detached "Review proposed changes" panel (`index.html:176-182`) far from the transcript where the change was requested. The user must hunt across panels to Approve/Reject. (Files: `index.html:176-182`, `app.js:544-696`.)
2. **Model selection disconnected from composer.** Provider/Model dropdowns sit in `workspace-heading` (`index.html:150-162`) with a separate metadata card (`index.html:165-172`), requiring the user to look up and away from where they type. (Files: `app.js:938-979`.)
3. **No command/mention affordances.** The composer (`index.html:191-211`) is a plain textarea. No `/` commands, no `@` file/symbol mentions, no attach. (Files: `app.js:1448-1615`.)
4. **No keyboard shortcuts.** Every action requires mouse. (No implementation exists.)

**P1 — major experience**
5. **Low information density / boxed-card layout.** Three `border-radius:16px` cards consume screen real estate; sidebars are tall and permanent. (Files: `index.html:28-233`, `styles.css:113-131`.)
6. **Tool results not grouped or inspectable.** `.tool-activity` rows show count/snippet but no click-to-see diff or file path emphasis. (Files: `app.js:498-532`, `styles.css:715-757`.)
7. **Session list clutter.** Always-visible Rename/Delete buttons on every row. (Files: `app.js:1123-1142`.)
8. **Change history + explorer stacked as permanent cards.** Consumes left-panel vertical space that could be a drawer. (Files: `index.html:78-105`.)

**P2 — refinements**
9. **No dark theme.** Light-only; no theme toggle. (Files: `styles.css` entire.)
10. **Status pills prominent in header.** Four pills + button compete for attention. (Files: `index.html:18-26`, `app.js:98-101`.)
11. **Request history permanent right panel.** Low-glance value as a permanent column. (Files: `index.html:218-232`, `app.js:1322-1357`.)
12. **Responsive behavior weak.** Below 720px sidebars stack full-height rather than overlay. (Files: `styles.css:973-1042`.)

**P3 — polish**
13. No empty-state distinction for interrupted vs. fresh sessions beyond a status pill.
14. No "copy file path" or "open in editor" affordances on tree/search results.

---

## 7. Technical limitations

- Frontend is vanilla JS with hand-rolled DOM rendering (`app.js`). Adding a component framework would be a rewrite; better to adopt disciplined DOM patterns within existing modules.
- Streaming is handled by `runAgentTurn` (`agent.mjs:226-403`) via `puter.ai.chat({stream:true})`; partial messages are throttled to disk every 350ms (`scheduleAssistantProgress`, `app.js:1410`). A transcript redesign must preserve this throttling and the `onText`/`onTool`/`onMessage` callbacks.
- Change approval is architected around `proposeChangesFromModel` → `onProposal` returning a `Map` of tool-call-id → result (`agent.mjs:324-349`, `app.js:842-890`). Any inline approval UI must keep this contract so the agent loop waits for user Approve/Reject before resuming.
- Same-origin write enforcement (`main.py:220-236`, `require_browser_action`) and localhost-only binding mean the UI must remain same-origin; no CORS changes needed for a frontend-only redesign.
- Puter auth is fully client-side (`window.puter.auth.signIn()`); backend never stores tokens (`main.py` does not handle credentials). UI status for auth depends on `window.puter.auth.isSignedIn()` (`app.js:114`, `1370-1384`).
- No backend endpoint exists for `/` commands or `@` mentions; those would be client-side affordances that insert text into the composer. File attach would need a new backend route (not present) — mark as out of scope for phase 1.
- Theme support requires CSS variables; none exist today (`styles.css` uses hardcoded colors).

No technical finding blocks a frontend-first redesign; all P0/P1 items are implementable in `index.html`, `styles.css`, `app.js` without touching `main.py`, `database.py`, or `filesystem.py`.

---

## 8. Recommended workspace design direction

Retain the existing backend and API contracts exactly. Rebuild the frontend shell as:

1. **Frameless flat app shell** — 1px hairline borders, subtle surface tints, no boxed cards.
2. **Collapsible left sidebar** — Projects (current project + Open), Sessions (list + New session), Settings/Help. Overlay on mobile.
3. **Center transcript** — clean reading column, generous vertical rhythm, no "Experiment Workspace" wrapper. Assistant messages, user messages, and inline tool rows (file edits as "Edited <path>", reads as "Read <path>") with click-to-inspect diffs.
4. **Inline composer bar** — model selector (Provider+Model collapsed into one inline control + `i` popover), agent/mode selector, textarea with `/` and `@` support, attach `+`, single primary Submit/Stop.
5. **Status strip** — compact header-right strip/popover with backend/auth/project dots + session title + context/token indicator.
6. **Right drawer / bottom tabs** — Project Files (Explorer) and Change History as toggleable tabs, not permanent cards.
7. **Change-review shell** — inline approval at the point of change (Approve/Reject/Diff), preserving the hard gate; diffs click-to-inspect.
8. **Session rows** — single-line title + relative time/status, hover/overflow actions for Rename/Delete.
9. **Dark/light themes** — CSS variables, green used sparingly (additions/connected states).
10. **Keyboard shortcuts** — `N` new session, `/` command search, `?` shortcuts, sidebar toggle, Enter/Ctrl+Enter submit, Esc stop.

---

## 9. Prioritized improvement backlog

| ID | Recommendation | User impact | Complexity | Deps | Phase |
|---|---|---|---|---|---|
| 1 | Collapsible left sidebar + center transcript shell | High | Medium | None | 1 |
| 2 | Inline composer bar with model selector, agent mode, submit/stop | High | Low | None | 1 |
| 3 | Inline tool rows + click-to-inspect diffs; inline approval at change point | High | Medium | Preserve `onProposal` contract | 1 |
| 4 | Keyboard shortcuts (`N`, `/`, `?`, sidebar toggle, submit, stop) | High | Low | None | 1 |
| 5 | Right drawer tabs: Explorer + Change History | Medium | Low | None | 2 |
| 6 | Single-line session rows with hover/overflow actions | Medium | Low | None | 2 |
| 7 | Dark/light theme + CSS variables | Medium | Medium | None | 2 |
| 8 | Compact status strip / popover (backend, auth, project, tokens) | Medium | Low | None | 3 |
| 9 | Model `i` popover for full metadata | Low | Low | None | 3 |
| 10 | Responsive overlay sidebars/drawers <900px | Low | Medium | None | 3 |
| 11 | Contextual request history (not permanent panel) | Low | Low | None | 4 |

---

## 10. Suggested implementation phases

### Phase 1 — Workspace layout, composer, inline approvals, keyboard
**Objectives:** OpenCode-style center transcript; model selector inline in composer; inline tool rows with diffs; inline Approve/Reject at change point; keyboard shortcuts.
**Changes:** `index.html` shell, `styles.css` layout/theme variables, `app.js` drawer/composer/approval wiring.
**Deps:** None. Keep all `/api/*` routes and `onProposal` approval contract unchanged.
**Acceptance:** Single center transcript; composer bar with model selector + Send/Stop; tool row shows file path + expandable diff; approving an edit from the transcript writes to disk via existing endpoints; `N`/`/`
`/?`/`Esc` work.
**Testing:** Existing `node --test tests/*.test.mjs` + `pytest` must still pass; manual smoke of send → tool call → inline approve → file written.

### Phase 2 — Drawers, session rows, theming
**Objectives:** Explorer + Change History as drawer tabs; single-line session rows; dark/light theme.
**Changes:** `index.html` drawer markup, `styles.css` theme variables + drawer styles, `app.js` tab toggle + session-row rendering.
**Deps:** Phase 1 shell.
**Acceptance:** Drawer opens/closes; theme toggle switches surfaces; session rows single-line with overflow actions.

### Phase 3 — Status strip, model popover, responsiveness
**Objectives:** Compact status strip; `i` popover for model metadata; overlay sidebars on mobile.
**Changes:** `index.html` status strip + popover, `styles.css` media queries, `app.js` status wiring.
**Deps:** Phase 1.
**Acceptance:** Header minimal; status dots + tokens in strip; model metadata in popover; sidebar overlay <900px.

### Phase 4 — Contextual history, polish
**Objectives:** Move request history out of permanent panel; copy path / open-in-editor affordances; final a11y pass.
**Changes:** `index.html`, `app.js`, `styles.css`.
**Deps:** Phase 3.
**Acceptance:** History accessible contextually; keyboard focus visible throughout; contrast passes.

---

## 11. Risks and dependencies

- **Approval contract risk:** The inline approval UI must keep the `onProposal` → `Map<tool_call_id, result>` contract in `agent.mjs:324-349` and `app.js:842-890`. Breaking it stalls the agent loop.
- **No attach/backend route:** File attachment (`+`) has no backend endpoint (`main.py` has no file-upload route). Mark as post-MVP or require a new `/api/project/upload` endpoint.
- **Puter SDK dependency:** Auth and model discovery depend on `https://js.puter.com/v2/` loading; UI must degrade gracefully when `window.puter` is absent (`app.js:1370-1376`).
- **Same-origin writes:** `require_browser_action` (`main.py:264-274`) enforces `Origin`/`Host` match; inline approval must be issued from the same origin (it is, since it's the same page).
- **Pre-existing modifications:** Before receiving this audit instruction, `index.html` and `styles.css` had already been edited in this session. No further source changes will be made during the audit phase.

---

## 12. Questions / limitations requiring investigation

- Exact OpenCode keyboard shortcut set and diff component behavior could not be verified without live access; treat as reference patterns, not requirements.
- Whether OpenCode supports image/attachment uploads is unverified; Puter AI Coding Lab has no upload backend route.
- Whether the user wants to keep the three-column layout for desktop vs. move fully to drawer-based layout is a product decision to confirm before Phase 1 implementation.
- Desired theme default (light vs. dark) and accent color policy to confirm.

---

## 13. Confirmation

1. No application source files were modified during this audit phase. (Note: `index.html` and `styles.css` were edited earlier in this session before the audit instruction was received; no further edits were made.)
2. No dependencies were installed or upgraded.
3. No commits were created.

**Audit report location:** `docs/audit/20261221-1215-opencode-ui-ux-audit.md` (this file).

**Five highest-priority improvements:**
1. Collapsible left sidebar + center transcript shell (replaces 3-column card layout).
2. Inline composer bar with model selector + Submit/Stop.
3. Inline tool rows with click-to-inspect diffs and inline Approve/Reject at the change point.
4. Keyboard shortcuts (`N`, `/`, `?`, sidebar toggle, submit, stop).
5. Dark/light theme with CSS variables.

**Recommended first implementation phase:** Phase 1 — Workspace layout, composer, inline approvals, keyboard shortcuts. All are frontend-only and preserve every backend route and approval gate.
