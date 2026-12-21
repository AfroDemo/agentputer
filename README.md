# Puter AI Coding Lab

Puter AI Coding Lab is an experimental, local-first workspace for evaluating coding models through Puter.js. Phase 1 provides a browser chat dashboard and a small localhost-only FastAPI service; it does not inspect or modify projects.

## Architecture

- FastAPI serves the dashboard and provides health, model configuration, and local request-history endpoints.
- The browser loads the official Puter.js SDK and sends chat requests directly to Puter. Puter handles authentication and its User-Pays flow; the backend never receives or stores Puter credentials.
- SQLite stores request metadata (model, timing, outcome, and character counts). Prompts and responses remain in the current browser tab and are not written to the database.
- Future filesystem, terminal, Git, and approval tools are intentionally out of scope for this phase.

## Prerequisites

- Python 3.12 or newer
- Internet access for the Puter.js SDK and Puter services

## Installation

From the project directory:

```bash
python3 -m venv .venv
source .venv/bin/activate
python -m pip install -e ".[test]"
```

On Windows, activate the environment with `.venv\Scripts\activate`.

## Startup

```bash
python -m app
```

Open [http://127.0.0.1:8000](http://127.0.0.1:8000). The bundled launcher binds to `127.0.0.1` only. Do not expose it through a public interface or reverse proxy.

## Puter authentication

Select **Sign in with Puter** in the dashboard. The official SDK opens Puter's sign-in flow in a browser popup. The app does not ask for API keys or auth tokens. Allow pop-ups for localhost if the browser blocks the sign-in window. AI usage follows Puter's User-Pays model and is charged to the signed-in user's account according to Puter's terms and allowance.

## Models

The initial configured model IDs are listed in Puter's current [DeepSeek catalogue](https://developer.puter.com/ai/deepseek/):

- DeepSeek V4 Flash — `deepseek/deepseek-v4-flash`
- DeepSeek V4 Pro — `deepseek/deepseek-v4-pro`
- DeepSeek V3.2 — `deepseek/deepseek-v3.2`

Puter's model list API is checked after authentication to display the current model names when available. Change the configured list by setting `PUTER_MODEL_IDS` to a comma-separated list of Puter model IDs. The configured models are passed to Puter.js from the browser.

The app requests streaming chat responses. Token usage is shown only when the stream provides token counts; Puter/model/provider availability and exact response metadata can vary.

## Tests

```bash
python -m pytest
```

## Limitations

- Phase 1 does not implement project selection, source browsing, editing, shell execution, Git operations, or an autonomous tool loop.
- Conversation messages live only in browser memory and are lost when the page is reloaded.
- Request history intentionally omits prompt/response text and authentication information.
- Actual Puter authentication and model responses require a real browser session, network access, and a signed-in Puter account; automated tests do not simulate those external services.
