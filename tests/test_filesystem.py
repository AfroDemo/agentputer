from pathlib import Path
from uuid import UUID

import pytest
from fastapi.testclient import TestClient

from app.config import ModelOption
from app.main import create_app


MODEL_ID = "deepseek/deepseek-v4-flash"


def make_client(tmp_path):
    database = tmp_path / "lab-data" / "experiments.sqlite3"
    application = create_app(
        models=(ModelOption("DeepSeek V4 Flash", MODEL_ID),),
        db_path=database,
    )
    return TestClient(application, base_url="http://localhost"), database


def choose_project(client, root: Path) -> dict[str, object]:
    response = client.post("/api/project", json={"path": str(root)})
    assert response.status_code == 200
    return response.json()["project"]


def execute_tool(client, project_id: str, name: str, arguments: dict[str, object]):
    return client.post(
        "/api/tools/execute",
        json={"project_id": project_id, "name": name, "arguments": arguments},
    )


def test_project_selection_validates_and_persists_last_project(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    client, database = make_client(tmp_path)

    with client:
        invalid = client.post("/api/project", json={"path": str(tmp_path / "missing")})
        not_directory = client.post(
            "/api/project",
            json={"path": str(tmp_path / "pyproject.toml")},
        )
        selected_first = choose_project(client, first)
        selected_second = choose_project(client, second)
        current = client.get("/api/project")

    assert invalid.status_code == 422
    assert not_directory.status_code == 422
    assert selected_first["path"] == str(first.resolve())
    assert selected_second["path"] == str(second.resolve())
    assert selected_first["id"] != selected_second["id"]
    assert current.json()["project"]["path"] == str(second.resolve())
    assert UUID(selected_second["id"])

    restored, _ = make_client(tmp_path)
    with restored:
        current_after_restart = restored.get("/api/project")
    assert current_after_restart.json()["project"]["id"] == selected_second["id"]
    assert database.exists()


def test_directory_listing_identifies_files_and_hides_excluded_items(tmp_path):
    root = tmp_path / "repository"
    (root / "src").mkdir(parents=True)
    (root / ".git").mkdir()
    (root / "node_modules").mkdir()
    (root / "vendor").mkdir()
    (root / "src" / "app.py").write_text("print('hello')\n", encoding="utf-8")
    (root / ".env").write_text("API_KEY=not-for-reading", encoding="utf-8")
    (root / ".ENV.local").write_text("TOKEN=not-for-reading", encoding="utf-8")
    (root / ".git" / "config").write_text("internal", encoding="utf-8")
    (root / "node_modules" / "package.json").write_text("{}", encoding="utf-8")
    (root / "vendor" / "autoload.php").write_text("<?php", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        choose_project(client, root)
        listing = client.get("/api/project/tree")
        source_listing = client.get("/api/project/tree", params={"path": "src"})

    entries = listing.json()["entries"]
    assert [entry["name"] for entry in entries] == ["src"]
    assert entries[0]["kind"] == "directory"
    source_file = source_listing.json()["entries"][0]
    assert source_file["path"] == "src/app.py"
    assert source_file["extension"] == ".py"
    assert source_file["size_bytes"] > 0
    assert source_file["mime_type"] in ("text/x-python", "text/plain", "application/octet-stream")


def test_file_preview_returns_utf8_text_and_line_numbers(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    content = "first line\ncafé second line\nlast line\n"
    (root / "notes.txt").write_text(content, encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        choose_project(client, root)
        full_file = client.get("/api/project/file", params={"path": "notes.txt"})
        selected_lines = client.post(
            "/api/tools/execute",
            json={
                "project_id": client.get("/api/project").json()["project"]["id"],
                "name": "read_file",
                "arguments": {"path": "notes.txt", "start_line": 2, "end_line": 2},
            },
        )

    assert full_file.status_code == 200
    assert full_file.json()["content"] == content
    assert full_file.json()["line_start"] == 1
    assert selected_lines.status_code == 200
    assert selected_lines.json()["ok"] is True
    assert selected_lines.json()["result"]["content"] == "café second line"
    assert selected_lines.json()["result"]["line_start"] == 2
    assert selected_lines.json()["result"]["line_end"] == 2


def test_binary_files_are_rejected_without_returning_bytes(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    (root / "image.bin").write_bytes(b"\x89PNG\x00binary")
    client, _ = make_client(tmp_path)

    with client:
        project = choose_project(client, root)
        preview = client.get("/api/project/file", params={"path": "image.bin"})
        tool_result = execute_tool(client, project["id"], "read_file", {"path": "image.bin"})

    assert preview.status_code == 400
    assert "Binary files" in preview.json()["detail"]
    assert tool_result.json()["ok"] is False
    assert tool_result.json()["code"] == "binary_file"
    assert "binary" in tool_result.json()["error"].lower()


def test_file_size_limit_is_enforced(tmp_path, monkeypatch):
    root = tmp_path / "repository"
    root.mkdir()
    (root / "large.txt").write_text("x" * 2048, encoding="utf-8")
    monkeypatch.setenv("PUTER_LAB_MAX_FILE_SIZE", "1024")
    client, _ = make_client(tmp_path)

    with client:
        choose_project(client, root)
        response = client.get("/api/project/file", params={"path": "large.txt"})

    assert response.status_code == 413
    assert "1024-byte" in response.json()["detail"]


def test_path_traversal_and_symbolic_link_escapes_are_blocked(tmp_path):
    root = tmp_path / "repository"
    outside = tmp_path / "outside"
    root.mkdir()
    outside.mkdir()
    (outside / "data.txt").write_text("outside project", encoding="utf-8")
    (root / "escape").symlink_to(outside, target_is_directory=True)
    client, _ = make_client(tmp_path)

    with client:
        project = choose_project(client, root)
        traversal = client.get("/api/project/file", params={"path": "../../outside/data.txt"})
        symlink = client.get("/api/project/file", params={"path": "escape/data.txt"})
        listing = client.get("/api/project/tree")
        tool_escape = execute_tool(
            client,
            project["id"],
            "read_file",
            {"path": "escape/data.txt"},
        )

    assert traversal.status_code == 400
    assert "Path traversal" in traversal.json()["detail"]
    assert symlink.status_code == 400
    assert "escape" not in [entry["name"] for entry in listing.json()["entries"]]
    assert tool_escape.json()["ok"] is False
    assert tool_escape.json()["code"] == "symlink_or_not_directory"


def test_sensitive_paths_and_custom_exclusions_are_not_accessible(tmp_path, monkeypatch):
    root = tmp_path / "repository"
    root.mkdir()
    (root / "settings.toml").write_text("safe", encoding="utf-8")
    (root / "notes.md").write_text("custom excluded", encoding="utf-8")
    (root / "cloud_credentials.json").write_text("secret", encoding="utf-8")
    (root / "private.key").write_text("secret", encoding="utf-8")
    monkeypatch.setenv("PUTER_LAB_EXCLUDE", "*.md")
    client, _ = make_client(tmp_path)

    with client:
        project = choose_project(client, root)
        listing = client.get("/api/project/tree")
        hidden_file = client.get("/api/project/file", params={"path": "cloud_credentials.json"})
        custom_excluded = execute_tool(
            client,
            project["id"],
            "read_file",
            {"path": "notes.md"},
        )

    names = {entry["name"] for entry in listing.json()["entries"]}
    assert names == {"settings.toml"}
    assert hidden_file.status_code == 400
    assert "excluded" in hidden_file.json()["detail"].lower()
    assert custom_excluded.json()["ok"] is False
    assert custom_excluded.json()["code"] == "excluded_path"


def test_search_supports_case_insensitive_filename_content_and_extensions(tmp_path):
    root = tmp_path / "repository"
    (root / "src").mkdir(parents=True)
    (root / "src" / "Module.py").write_text(
        "FastAPI handles requests\nfastapi powers routing\n",
        encoding="utf-8",
    )
    (root / "src" / "other.txt").write_text("FastAPI in a text file\n", encoding="utf-8")
    client, _ = make_client(tmp_path)

    with client:
        choose_project(client, root)
        content = client.post(
            "/api/project/search",
            json={
                "query": "FASTAPI",
                "search_in": "content",
                "case_sensitive": False,
                "extensions": [".py"],
            },
        )
        filenames = client.post(
            "/api/project/search",
            json={"query": "module", "search_in": "filename", "case_sensitive": False},
        )

    assert content.status_code == 200
    assert [(match["path"], match["line"]) for match in content.json()["matches"]] == [
        ("src/Module.py", 1),
        ("src/Module.py", 2),
    ]
    assert filenames.status_code == 200
    assert filenames.json()["matches"][0]["path"] == "src/Module.py"
    assert filenames.json()["matches"][0]["line"] is None


def test_agent_tools_run_consecutively_and_return_tool_errors(tmp_path):
    root = tmp_path / "repository"
    root.mkdir()
    (root / "main.py").write_text("print('hello')\n", encoding="utf-8")
    (root / "image.bin").write_bytes(b"\x00binary")
    client, _ = make_client(tmp_path)

    with client:
        project = choose_project(client, root)
        structure = execute_tool(client, project["id"], "get_project_structure", {})
        listing = execute_tool(client, project["id"], "list_directory", {"path": ""})
        info = execute_tool(client, project["id"], "get_file_info", {"path": "main.py"})
        search = execute_tool(
            client,
            project["id"],
            "search_files",
            {"query": "hello", "search_in": "content"},
        )
        binary_error = execute_tool(client, project["id"], "read_file", {"path": "image.bin"})
        unknown_tool = execute_tool(client, project["id"], "run_shell", {})

    assert structure.json()["ok"] is True
    assert listing.json()["ok"] is True
    assert info.json()["result"]["extension"] == ".py"
    assert search.json()["result"]["matches"][0]["line"] == 1
    assert binary_error.json()["ok"] is False
    assert binary_error.json()["code"] == "binary_file"
    assert unknown_tool.json()["ok"] is False
    assert unknown_tool.json()["code"] == "unknown_tool"


def test_project_tool_calls_must_match_current_project_and_origin(tmp_path):
    first = tmp_path / "first"
    second = tmp_path / "second"
    first.mkdir()
    second.mkdir()
    client, _ = make_client(tmp_path)

    with client:
        old_project = choose_project(client, first)
        choose_project(client, second)
        stale_call = execute_tool(
            client,
            old_project["id"],
            "list_directory",
            {"path": ""},
        )
        cross_origin = client.post(
            "/api/project",
            json={"path": str(first)},
            headers={"origin": "http://attacker.example"},
        )

    assert stale_call.status_code == 409
    assert cross_origin.status_code == 403


def test_project_tools_require_a_selected_project(tmp_path):
    client, _ = make_client(tmp_path)
    with client:
        response = client.get("/api/project/tree")
    assert response.status_code == 409


def test_filesystem_exclusions_reject_invalid_patterns():
    from app.filesystem import configured_exclusions

    with pytest.raises(ValueError, match="Invalid filesystem exclusion"):
        configured_exclusions("../outside")
