from uuid import uuid4
from subprocess import CompletedProcess

from fastapi.testclient import TestClient

from app.main import create_app


DEFAULT_MODEL = "test-provider/test-model"


def make_client(tmp_path):
    app = create_app(db_path=tmp_path / "experiments.sqlite3")
    return TestClient(app, base_url="http://localhost")


def test_health_endpoint(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/health")

    assert response.status_code == 200
    assert response.json() == {"status": "ok"}


def test_untrusted_host_is_rejected(tmp_path):
    with make_client(tmp_path) as client:
        response = client.get("/api/health", headers={"host": "example.com"})

    assert response.status_code == 400


def test_dashboard_and_static_frontend_load(tmp_path):
    with make_client(tmp_path) as client:
        dashboard = client.get("/")
        javascript = client.get("/static/app.js")
        agent_module = client.get("/static/agent.mjs")
        catalogue_module = client.get("/static/catalogue.mjs")

    assert dashboard.status_code == 200
    assert "Puter AI Coding Lab" in dashboard.text
    assert "/static/app.js" in dashboard.text
    assert javascript.status_code == 200
    assert "runAgentTurn" in javascript.text
    assert agent_module.status_code == 200
    assert "puter.ai.chat" in agent_module.text
    assert catalogue_module.status_code == 200
    assert "listModelProviders" in catalogue_module.text


def test_dynamic_model_identifier_is_accepted_in_history(tmp_path):
    with make_client(tmp_path) as client:
        response = client.post(
            "/api/requests",
            json={
                "request_id": str(uuid4()),
                "model": "deepseek:deepseek/deepseek-flash",
                "duration_ms": 1,
                "success": True,
                "prompt_chars": 1,
                "response_chars": 1,
                "error_code": None,
            },
        )

    assert response.status_code == 201


def test_native_folder_picker_returns_a_valid_directory(tmp_path, monkeypatch):
    project = tmp_path / "chosen-project"
    project.mkdir()
    monkeypatch.setattr("app.main.shutil.which", lambda _: "/usr/bin/zenity")
    monkeypatch.setattr(
        "app.main.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(args[0], 0, stdout=f"{project}\n", stderr=""),
    )

    with make_client(tmp_path) as client:
        response = client.post("/api/project/pick")

    assert response.status_code == 200
    assert response.json() == {"path": str(project), "cancelled": False}


def test_native_folder_picker_cancellation_is_not_an_error(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.shutil.which", lambda _: "/usr/bin/zenity")
    monkeypatch.setattr(
        "app.main.subprocess.run",
        lambda *args, **kwargs: CompletedProcess(args[0], 1, stdout="", stderr=""),
    )

    with make_client(tmp_path) as client:
        response = client.post("/api/project/pick")

    assert response.status_code == 200
    assert response.json() == {"path": None, "cancelled": True}


def test_native_folder_picker_unavailable_keeps_path_fallback(tmp_path, monkeypatch):
    monkeypatch.setattr("app.main.shutil.which", lambda _: None)

    with make_client(tmp_path) as client:
        response = client.post("/api/project/pick")

    assert response.status_code == 503
    assert "enter the path manually" in response.json()["detail"]


def test_invalid_requests_are_rejected(tmp_path):
    with make_client(tmp_path) as client:
        malformed = client.post(
            "/api/requests",
            json={
                "request_id": str(uuid4()),
                "model": DEFAULT_MODEL,
                "duration_ms": -1,
                "success": True,
                "prompt_chars": 1,
                "response_chars": 1,
                "error_code": None,
            },
        )
        invalid_model_id = client.post(
            "/api/requests",
            json={
                "request_id": str(uuid4()),
                "model": "model\nwith newline",
                "duration_ms": 1,
                "success": True,
                "prompt_chars": 1,
                "response_chars": 1,
                "error_code": None,
            },
        )
        unexpected_content = client.post(
            "/api/requests",
            json={
                "request_id": str(uuid4()),
                "model": DEFAULT_MODEL,
                "duration_ms": 1,
                "success": True,
                "prompt_chars": 1,
                "response_chars": 1,
                "error_code": None,
                "prompt": "must not be logged",
            },
        )

    assert malformed.status_code == 422
    assert invalid_model_id.status_code == 422
    assert unexpected_content.status_code == 422


def test_request_history_records_metadata_only_and_errors(tmp_path):
    request_id = str(uuid4())
    with make_client(tmp_path) as client:
        created = client.post(
            "/api/requests",
            json={
                "request_id": request_id,
                "model": DEFAULT_MODEL,
                "duration_ms": 850,
                "success": False,
                "prompt_chars": 42,
                "response_chars": 0,
                "error_code": "provider",
            },
        )
        history = client.get("/api/requests")

    assert created.status_code == 201
    assert history.status_code == 200
    entry = history.json()["requests"][0]
    assert entry["request_id"] == request_id
    assert entry["model"] == DEFAULT_MODEL
    assert entry["duration_ms"] == 850
    assert entry["success"] is False
    assert entry["error_code"] == "provider"
    assert "prompt" not in entry
    assert "response" not in entry


def test_duplicate_request_id_is_rejected(tmp_path):
    request_id = str(uuid4())
    payload = {
        "request_id": request_id,
        "model": DEFAULT_MODEL,
        "duration_ms": 1,
        "success": True,
        "prompt_chars": 1,
        "response_chars": 1,
        "error_code": None,
    }
    with make_client(tmp_path) as client:
        first = client.post("/api/requests", json=payload)
        duplicate = client.post("/api/requests", json=payload)

    assert first.status_code == 201
    assert duplicate.status_code == 409
