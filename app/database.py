import sqlite3
from datetime import datetime, timezone
from pathlib import Path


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
