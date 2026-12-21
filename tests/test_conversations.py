import sqlite3
from uuid import uuid4

from fastapi.testclient import TestClient

from app.database import initialize_database
from app.main import create_app


def make_client(tmp_path):
    database = tmp_path / "experiments.sqlite3"
    return TestClient(create_app(db_path=database), base_url="http://localhost"), database


def select_project(client, root):
    response = client.post("/api/project", json={"path": str(root)})
    assert response.status_code == 200
    return response.json()["project"]


def create_conversation(client, provider="deepseek", model="deepseek:model"):
    response = client.post(
        "/api/conversations",
        json={"provider_id": provider, "model_id": model},
    )
    assert response.status_code == 201
    return response.json()["conversation"]


def save_message(client, conversation_id, message, **metadata):
    return client.put(
        f"/api/conversations/{conversation_id}/messages",
        json={
            "message_id": str(metadata.pop("message_id", uuid4())),
            "message": message,
            **metadata,
        },
    )


def test_conversation_messages_persist_in_order_and_auto_title(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        selected = select_project(client, project)
        conversation = create_conversation(client)
        system_message = {"role": "system", "content": "Read-only assistant."}
        user_message = {"role": "user", "content": "Explain the project architecture"}
        assistant_message = {"role": "assistant", "content": "It contains an API."}
        for message in (system_message, user_message, assistant_message):
            response = save_message(client, conversation["id"], message)
            assert response.status_code == 200
        save_message(
            client,
            conversation["id"],
            {"role": "user", "content": "A follow-up question"},
        )
        opened = client.get(f"/api/conversations/{conversation['id']}")
        listing = client.get("/api/conversations")
        active = client.get("/api/conversations/active")

    assert opened.status_code == 200
    data = opened.json()
    assert data["project"]["path"] == selected["path"]
    assert data["conversation"]["model_id"] == "deepseek:model"
    assert data["messages"][-1]["sequence"] == 4
    assert [entry["message"] for entry in data["messages"]] == [
        system_message,
        user_message,
        assistant_message,
        {"role": "user", "content": "A follow-up question"},
    ]
    assert listing.json()["conversations"][0]["title"] == "Explain the project architecture"
    assert active.json()["conversation"]["id"] == conversation["id"]


def test_opening_conversation_preserves_selected_project_context(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    (project / "notes.txt").write_text("project context remains selected", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        selected = select_project(client, project)
        conversation = create_conversation(client)
        opened = client.get(f"/api/conversations/{conversation['id']}")
        active = client.get("/api/conversations/active")
        current = client.get("/api/project").json()["project"]
        tool_result = client.post(
            "/api/tools/execute",
            json={
                "project_id": selected["id"],
                "name": "read_file",
                "arguments": {"path": "notes.txt"},
            },
        )

    assert opened.json()["project"]["id"] == selected["id"]
    assert active.json()["project"]["id"] == selected["id"]
    assert current["id"] == selected["id"]
    assert tool_result.status_code == 200
    assert tool_result.json()["result"]["content"] == "project context remains selected"


def test_tool_calls_and_results_are_restored_and_duplicate_writes_are_idempotent(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    client, _ = make_client(tmp_path)
    assistant_id = uuid4()
    assistant = {
        "role": "assistant",
        "content": None,
        "tool_calls": [
            {
                "id": "call-read-1",
                "type": "function",
                "function": {"name": "read_file", "arguments": '{"path":"README.md"}'},
            }
        ],
    }

    with client:
        select_project(client, project)
        conversation = create_conversation(client)
        first = save_message(
            client,
            conversation["id"],
            assistant,
            message_id=assistant_id,
            provider_id="deepseek",
            model_id="deepseek:model",
        )
        duplicate = save_message(
            client,
            conversation["id"],
            assistant,
            message_id=assistant_id,
            provider_id="deepseek",
            model_id="deepseek:model",
        )
        tool_result = {
            "role": "tool",
            "tool_call_id": "call-read-1",
            "content": '{"ok":true,"result":{"content":"source"}}',
        }
        save_message(client, conversation["id"], tool_result)
        opened = client.get(f"/api/conversations/{conversation['id']}")

    assert first.status_code == 200
    assert duplicate.status_code == 200
    assert duplicate.json()["message"]["sequence"] == first.json()["message"]["sequence"]
    assert [entry["message"]["role"] for entry in opened.json()["messages"]] == ["assistant", "tool"]
    assert opened.json()["messages"][0]["model_id"] == "deepseek:model"


def test_partial_message_updates_keep_latest_revision(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    client, _ = make_client(tmp_path)
    message_id = uuid4()

    with client:
        select_project(client, project)
        conversation = create_conversation(client)
        save_message(
            client,
            conversation["id"],
            {"role": "assistant", "content": "newer"},
            message_id=message_id,
            complete=False,
            revision=2,
        )
        save_message(
            client,
            conversation["id"],
            {"role": "assistant", "content": "older"},
            message_id=message_id,
            complete=False,
            revision=1,
        )
        opened = client.get(f"/api/conversations/{conversation['id']}")

    assert opened.json()["messages"][0]["message"]["content"] == "newer"
    assert opened.json()["messages"][0]["revision"] == 2
    assert opened.json()["messages"][0]["complete"] is False


def test_rename_and_model_update_preserve_history(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        select_project(client, project)
        conversation = create_conversation(client)
        save_message(client, conversation["id"], {"role": "user", "content": "Keep this"})
        renamed = client.patch(
            f"/api/conversations/{conversation['id']}",
            json={"title": "Design discussion"},
        )
        changed_model = client.patch(
            f"/api/conversations/{conversation['id']}",
            json={"provider_id": "openai", "model_id": "openai:model"},
        )
        opened = client.get(f"/api/conversations/{conversation['id']}")

    assert renamed.json()["conversation"]["title"] == "Design discussion"
    assert changed_model.json()["conversation"]["provider_id"] == "openai"
    assert opened.json()["conversation"]["model_id"] == "openai:model"
    assert opened.json()["messages"][0]["message"]["content"] == "Keep this"


def test_running_conversation_recovers_as_interrupted_with_valid_tool_history(tmp_path):
    project = tmp_path / "sample"
    project.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        select_project(client, project)
        conversation = create_conversation(client)
        client.put(
            f"/api/conversations/{conversation['id']}/status",
            json={"status": "running"},
        )
        save_message(
            client,
            conversation["id"],
            {
                "role": "assistant",
                "content": None,
                "tool_calls": [
                    {
                        "id": "call-pending",
                        "type": "function",
                        "function": {"name": "read_file", "arguments": '{"path":"src.py"}'},
                    }
                ],
            },
        )
        first_open = client.get(f"/api/conversations/{conversation['id']}")
        second_open = client.get(f"/api/conversations/{conversation['id']}")

    assert first_open.json()["conversation"]["status"] == "interrupted"
    messages = first_open.json()["messages"]
    assert messages[-1]["message"]["tool_call_id"] == "call-pending"
    assert '"code":"interrupted"' in messages[-1]["message"]["content"]
    assert len(second_open.json()["messages"]) == 2


def test_project_association_delete_and_unavailable_project_are_preserved(tmp_path):
    project_a = tmp_path / "project-a"
    project_b = tmp_path / "project-b"
    project_a.mkdir()
    project_b.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        select_project(client, project_a)
        conversation_a = create_conversation(client)
        select_project(client, project_b)
        conversation_b = create_conversation(client)
        active_before_delete = client.get("/api/conversations")
        deleted = client.delete(f"/api/conversations/{conversation_a['id']}")
        assert deleted.status_code == 200
        active_after_delete = client.get("/api/conversations/active")
        select_project(client, project_a)
        active_after_switch = client.get("/api/conversations/active")
        still_there = client.get(f"/api/conversations/{conversation_b['id']}")
        select_project(client, project_b)
        project_b.rmdir()
        missing_project = client.get(f"/api/conversations/{conversation_b['id']}")

    assert still_there.json()["project"]["path"] == str(project_b)
    assert missing_project.json()["project"]["available"] is False
    assert missing_project.json()["conversation"]["project_path"] == str(project_b)
    assert active_before_delete.json()["active_conversation_id"] == conversation_b["id"]
    assert active_after_delete.json()["conversation"]["id"] == conversation_b["id"]
    assert active_after_switch.json() == {"conversation": None}


def test_existing_experiment_history_survives_database_migration(tmp_path):
    database = tmp_path / "existing.sqlite3"
    with sqlite3.connect(database) as connection:
        connection.execute(
            """
            CREATE TABLE request_history (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                request_id TEXT NOT NULL UNIQUE,
                created_at TEXT NOT NULL,
                model TEXT NOT NULL,
                duration_ms INTEGER NOT NULL,
                success INTEGER NOT NULL,
                prompt_chars INTEGER NOT NULL,
                response_chars INTEGER NOT NULL,
                error_code TEXT
            )
            """
        )
        connection.execute("CREATE TABLE app_settings (key TEXT PRIMARY KEY, value TEXT NOT NULL)")
        connection.execute(
            "INSERT INTO request_history VALUES (1, 'old-request', '2026-01-01', 'model-x', 12, 1, 2, 3, NULL)"
        )
        connection.execute("INSERT INTO app_settings VALUES ('selected_project_path', '/saved/project')")

    initialize_database(database)
    initialize_database(database)
    with sqlite3.connect(database) as connection:
        request = connection.execute(
            "SELECT request_id, model FROM request_history"
        ).fetchone()
        setting = connection.execute(
            "SELECT value FROM app_settings WHERE key = 'selected_project_path'"
        ).fetchone()
        version = connection.execute("PRAGMA user_version").fetchone()[0]
        foreign_keys = connection.execute("PRAGMA foreign_key_list(conversation_messages)").fetchall()

    assert request == ("old-request", "model-x")
    assert setting == ("/saved/project",)
    assert version == 2
    assert foreign_keys
    assert connection.execute(
        "SELECT name FROM sqlite_master WHERE type = 'table' AND name = 'change_proposals'"
    ).fetchone()
