import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from uuid import uuid4


def initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with sqlite3.connect(path, timeout=5) as connection:
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS request_history (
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS app_settings (
                key TEXT PRIMARY KEY,
                value TEXT NOT NULL
            )
            """
        )


def save_request(path: Path, entry: dict[str, object]) -> None:
    with sqlite3.connect(path, timeout=5) as connection:
        connection.execute(
            """
            INSERT INTO request_history (
                request_id, created_at, model, duration_ms, success,
                prompt_chars, response_chars, error_code
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?)
            """,
            (
                str(entry["request_id"]),
                datetime.now(timezone.utc).isoformat(),
                entry["model"],
                entry["duration_ms"],
                int(bool(entry["success"])),
                entry["prompt_chars"],
                entry["response_chars"],
                entry["error_code"],
            ),
        )


def list_requests(path: Path, limit: int) -> list[dict[str, object]]:
    with sqlite3.connect(path, timeout=5) as connection:
        connection.row_factory = sqlite3.Row
        rows = connection.execute(
            """
            SELECT request_id, created_at, model, duration_ms, success,
                   prompt_chars, response_chars, error_code
            FROM request_history
            ORDER BY id DESC
            LIMIT ?
            """,
            (limit,),
        ).fetchall()
    return [
        {
            **dict(row),
            "success": bool(row["success"]),
        }
        for row in rows
    ]


def save_selected_project(path: Path, project_root: Path) -> dict[str, str]:
    project = {
        "id": str(uuid4()),
        "path": str(project_root),
        "name": project_root.name or str(project_root),
    }
    with sqlite3.connect(path, timeout=5) as connection:
        connection.executemany(
            "INSERT INTO app_settings (key, value) VALUES (?, ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (
                ("selected_project_id", project["id"]),
                ("selected_project_path", project["path"]),
                ("selected_project_name", project["name"]),
            ),
        )
    return project


def get_selected_project(path: Path) -> dict[str, str] | None:
    with sqlite3.connect(path, timeout=5) as connection:
        rows = connection.execute(
            "SELECT key, value FROM app_settings WHERE key IN "
            "('selected_project_id', 'selected_project_path', 'selected_project_name')"
        ).fetchall()
    project = {key: value for key, value in rows}
    if not project.get("selected_project_id") or not project.get("selected_project_path"):
        return None
    root = Path(project["selected_project_path"])
    return {
        "id": project["selected_project_id"],
        "path": str(root),
        "name": project.get("selected_project_name") or root.name or str(root),
    }
