import json
import sqlite3
from datetime import datetime, timezone
from pathlib import Path
from typing import Any
from uuid import uuid4


def _now() -> str:
    return datetime.now(timezone.utc).isoformat()


def _connect(path: Path) -> sqlite3.Connection:
    connection = sqlite3.connect(path, timeout=5)
    connection.row_factory = sqlite3.Row
    connection.execute("PRAGMA foreign_keys = ON")
    return connection


def initialize_database(path: Path) -> None:
    path.parent.mkdir(parents=True, exist_ok=True)
    with _connect(path) as connection:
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
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS conversations (
                id TEXT PRIMARY KEY,
                title TEXT NOT NULL,
                title_is_auto INTEGER NOT NULL DEFAULT 1 CHECK (title_is_auto IN (0, 1)),
                project_path TEXT NOT NULL,
                project_name TEXT NOT NULL,
                provider_id TEXT NOT NULL,
                model_id TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'idle'
                    CHECK (status IN ('idle', 'running', 'interrupted')),
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                last_activity_at TEXT NOT NULL
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS conversation_messages (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                sequence INTEGER NOT NULL,
                role TEXT NOT NULL CHECK (role IN ('system', 'user', 'assistant', 'tool')),
                content TEXT,
                tool_calls_json TEXT,
                tool_call_id TEXT,
                name TEXT,
                message_json TEXT NOT NULL,
                complete INTEGER NOT NULL DEFAULT 1 CHECK (complete IN (0, 1)),
                revision INTEGER NOT NULL DEFAULT 0,
                provider_id TEXT,
                model_id TEXT,
                created_at TEXT NOT NULL,
                UNIQUE (conversation_id, sequence)
            )
            """
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversations_project_activity "
            "ON conversations(project_path, last_activity_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_conversation_messages_sequence "
            "ON conversation_messages(conversation_id, sequence)"
        )
        connection.execute("PRAGMA user_version = 1")


def save_request(path: Path, entry: dict[str, object]) -> None:
    with _connect(path) as connection:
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
    with _connect(path) as connection:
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
    with _connect(path) as connection:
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
    with _connect(path) as connection:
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


def create_conversation(
    path: Path,
    project_path: str,
    project_name: str,
    provider_id: str,
    model_id: str,
) -> dict[str, Any]:
    conversation_id = str(uuid4())
    timestamp = _now()
    conversation = {
        "id": conversation_id,
        "title": "New conversation",
        "title_is_auto": True,
        "project_path": project_path,
        "project_name": project_name,
        "provider_id": provider_id,
        "model_id": model_id,
        "status": "idle",
        "created_at": timestamp,
        "updated_at": timestamp,
        "last_activity_at": timestamp,
    }
    with _connect(path) as connection:
        connection.execute(
            """
            INSERT INTO conversations (
                id, title, title_is_auto, project_path, project_name,
                provider_id, model_id, status, created_at, updated_at, last_activity_at
            ) VALUES (?, ?, 1, ?, ?, ?, ?, 'idle', ?, ?, ?)
            """,
            (
                conversation_id,
                conversation["title"],
                project_path,
                project_name,
                provider_id,
                model_id,
                timestamp,
                timestamp,
                timestamp,
            ),
        )
        connection.execute(
            "INSERT INTO app_settings(key, value) VALUES('last_active_conversation_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (conversation_id,),
        )
    return conversation


def list_conversations(path: Path) -> list[dict[str, Any]]:
    with _connect(path) as connection:
        rows = connection.execute(
            """
            SELECT id, title, project_path, project_name, provider_id, model_id,
                   status, created_at, updated_at, last_activity_at
            FROM conversations
            ORDER BY last_activity_at DESC, created_at DESC
            """
        ).fetchall()
    return [dict(row) for row in rows]


def get_last_active_conversation_id(path: Path) -> str | None:
    with _connect(path) as connection:
        row = connection.execute(
            "SELECT value FROM app_settings WHERE key = 'last_active_conversation_id'"
        ).fetchone()
    return row["value"] if row else None


def clear_last_active_conversation(path: Path) -> None:
    with _connect(path) as connection:
        connection.execute(
            "DELETE FROM app_settings WHERE key = 'last_active_conversation_id'"
        )


def _message_record(
    message_id: str,
    conversation_id: str,
    sequence: int,
    message: dict[str, Any],
    complete: bool,
    revision: int,
    provider_id: str | None,
    model_id: str | None,
    timestamp: str,
) -> tuple[Any, ...]:
    content = message.get("content")
    if content is not None and not isinstance(content, str):
        raise ValueError("Message content must be a string or null.")
    tool_calls = message.get("tool_calls")
    if tool_calls is not None and not isinstance(tool_calls, list):
        raise ValueError("Message tool_calls must be a list.")
    return (
        message_id,
        conversation_id,
        sequence,
        message["role"],
        content,
        json.dumps(tool_calls, ensure_ascii=False) if tool_calls is not None else None,
        message.get("tool_call_id"),
        message.get("name"),
        json.dumps(message, ensure_ascii=False, separators=(",", ":")),
        int(complete),
        revision,
        provider_id,
        model_id,
        timestamp,
    )


def append_conversation_message(
    path: Path,
    conversation_id: str,
    message_id: str,
    message: dict[str, Any],
    *,
    complete: bool = True,
    revision: int = 0,
    provider_id: str | None = None,
    model_id: str | None = None,
) -> dict[str, Any] | None:
    role = message.get("role")
    if role not in {"system", "user", "assistant", "tool"}:
        raise ValueError("Unsupported conversation message role.")
    timestamp = _now()
    with _connect(path) as connection:
        conversation = connection.execute(
            "SELECT title, title_is_auto FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if conversation is None:
            return None

        existing = connection.execute(
            "SELECT sequence, revision, complete FROM conversation_messages "
            "WHERE id = ? AND conversation_id = ?",
            (message_id, conversation_id),
        ).fetchone()
        if existing:
            if revision > existing["revision"] or (complete and not existing["complete"]):
                record = _message_record(
                    message_id,
                    conversation_id,
                    existing["sequence"],
                    message,
                    complete,
                    revision,
                    provider_id,
                    model_id,
                    timestamp,
                )
                connection.execute(
                    """
                    UPDATE conversation_messages
                    SET role = ?, content = ?, tool_calls_json = ?, tool_call_id = ?, name = ?,
                        message_json = ?, complete = ?, revision = ?,
                        provider_id = ?, model_id = ?
                    WHERE id = ? AND conversation_id = ?
                    """,
                    (*record[3:13], message_id, conversation_id),
                )
        else:
            id_owner = connection.execute(
                "SELECT conversation_id FROM conversation_messages WHERE id = ?",
                (message_id,),
            ).fetchone()
            if id_owner is not None:
                raise ValueError("Message ID already belongs to another conversation.")
            max_sequence = connection.execute(
                "SELECT COALESCE(MAX(sequence), 0) FROM conversation_messages WHERE conversation_id = ?",
                (conversation_id,),
            ).fetchone()[0]
            sequence = max_sequence + 1
            record = _message_record(
                message_id,
                conversation_id,
                sequence,
                message,
                complete,
                revision,
                provider_id,
                model_id,
                timestamp,
            )
            connection.execute(
                """
                INSERT INTO conversation_messages (
                    id, conversation_id, sequence, role, content, tool_calls_json,
                    tool_call_id, name, message_json, complete, revision,
                    provider_id, model_id, created_at
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                record,
            )

        if role == "user" and conversation["title_is_auto"] and isinstance(message.get("content"), str):
            title = " ".join(message["content"].splitlines()[0].split())[:80].strip()
            if title:
                if len(" ".join(message["content"].splitlines()[0].split())) > 80:
                    title = f"{title[:77].rstrip()}..."
                connection.execute(
                    "UPDATE conversations SET title = ?, title_is_auto = 0 WHERE id = ?",
                    (title, conversation_id),
                )
        connection.execute(
            "UPDATE conversations SET updated_at = ?, last_activity_at = ? WHERE id = ?",
            (timestamp, timestamp, conversation_id),
        )
        row = connection.execute(
            "SELECT * FROM conversation_messages WHERE id = ?",
            (message_id,),
        ).fetchone()
    result = dict(row)
    result["message"] = json.loads(result.pop("message_json"))
    result["complete"] = bool(result["complete"])
    return result


def _recover_unanswered_tool_calls(connection: sqlite3.Connection, conversation_id: str) -> None:
    rows = connection.execute(
        "SELECT id, message_json FROM conversation_messages "
        "WHERE conversation_id = ? AND role = 'assistant' ORDER BY sequence",
        (conversation_id,),
    ).fetchall()
    responded = {
        row["tool_call_id"]
        for row in connection.execute(
            "SELECT tool_call_id FROM conversation_messages "
            "WHERE conversation_id = ? AND role = 'tool'",
            (conversation_id,),
        ).fetchall()
    }
    missing: list[str] = []
    for row in rows:
        message = json.loads(row["message_json"])
        for tool_call in message.get("tool_calls", []):
            call_id = tool_call.get("id")
            if isinstance(call_id, str) and call_id not in responded and call_id not in missing:
                missing.append(call_id)
    for call_id in missing:
        sequence = connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM conversation_messages WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()[0]
        message = {
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(
                {
                    "ok": False,
                    "code": "interrupted",
                    "error": "Tool execution was interrupted before a result was saved.",
                },
                separators=(",", ":"),
            ),
        }
        record = _message_record(
            str(uuid4()),
            conversation_id,
            sequence,
            message,
            True,
            0,
            None,
            None,
            _now(),
        )
        connection.execute(
            """
            INSERT INTO conversation_messages (
                id, conversation_id, sequence, role, content, tool_calls_json,
                tool_call_id, name, message_json, complete, revision,
                provider_id, model_id, created_at
            ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
            """,
            record,
        )


def get_conversation(path: Path, conversation_id: str) -> dict[str, Any] | None:
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        row = connection.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        if row is None:
            return None
        if row["status"] == "running":
            connection.execute(
                "UPDATE conversations SET status = 'interrupted' WHERE id = ?",
                (conversation_id,),
            )
        _recover_unanswered_tool_calls(connection, conversation_id)
        timestamp = _now()
        connection.execute(
            "UPDATE conversations SET last_activity_at = ?, updated_at = ? WHERE id = ?",
            (timestamp, timestamp, conversation_id),
        )
        connection.execute(
            "INSERT INTO app_settings(key, value) VALUES('last_active_conversation_id', ?) "
            "ON CONFLICT(key) DO UPDATE SET value = excluded.value",
            (conversation_id,),
        )
        conversation = connection.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
        messages = connection.execute(
            "SELECT id, sequence, message_json, complete, revision, provider_id, model_id, created_at "
            "FROM conversation_messages WHERE conversation_id = ? ORDER BY sequence",
            (conversation_id,),
        ).fetchall()
    return {
        "conversation": {**dict(conversation), "title_is_auto": bool(conversation["title_is_auto"])},
        "messages": [
            {
                "id": message["id"],
                "sequence": message["sequence"],
                "message": json.loads(message["message_json"]),
                "complete": bool(message["complete"]),
                "revision": message["revision"],
                "provider_id": message["provider_id"],
                "model_id": message["model_id"],
                "created_at": message["created_at"],
            }
            for message in messages
        ],
    }


def rename_conversation(path: Path, conversation_id: str, title: str) -> dict[str, Any] | None:
    timestamp = _now()
    with _connect(path) as connection:
        cursor = connection.execute(
            "UPDATE conversations SET title = ?, title_is_auto = 0, updated_at = ?, last_activity_at = ? "
            "WHERE id = ?",
            (title, timestamp, timestamp, conversation_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    result = dict(row)
    result["title_is_auto"] = bool(result["title_is_auto"])
    return result


def update_conversation_model(
    path: Path,
    conversation_id: str,
    provider_id: str,
    model_id: str,
) -> dict[str, Any] | None:
    timestamp = _now()
    with _connect(path) as connection:
        cursor = connection.execute(
            "UPDATE conversations SET provider_id = ?, model_id = ?, updated_at = ?, last_activity_at = ? "
            "WHERE id = ?",
            (provider_id, model_id, timestamp, timestamp, conversation_id),
        )
        if cursor.rowcount == 0:
            return None
        row = connection.execute(
            "SELECT * FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    result = dict(row)
    result["title_is_auto"] = bool(result["title_is_auto"])
    return result


def update_conversation_status(path: Path, conversation_id: str, status: str) -> bool:
    timestamp = _now()
    with _connect(path) as connection:
        cursor = connection.execute(
            "UPDATE conversations SET status = ?, updated_at = ?, last_activity_at = ? WHERE id = ?",
            (status, timestamp, timestamp, conversation_id),
        )
    return cursor.rowcount > 0


def delete_conversation(path: Path, conversation_id: str) -> bool:
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        cursor = connection.execute("DELETE FROM conversations WHERE id = ?", (conversation_id,))
        if cursor.rowcount == 0:
            return False
        active = connection.execute(
            "SELECT value FROM app_settings WHERE key = 'last_active_conversation_id'"
        ).fetchone()
        if active and active["value"] == conversation_id:
            next_active = connection.execute(
                "SELECT id FROM conversations ORDER BY last_activity_at DESC, created_at DESC LIMIT 1"
            ).fetchone()
            if next_active is None:
                connection.execute(
                    "DELETE FROM app_settings WHERE key = 'last_active_conversation_id'"
                )
            else:
                connection.execute(
                    "UPDATE app_settings SET value = ? WHERE key = 'last_active_conversation_id'",
                    (next_active["id"],),
                )
    return True
