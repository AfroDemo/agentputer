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
            """
            CREATE TABLE IF NOT EXISTS change_proposals (
                id TEXT PRIMARY KEY,
                conversation_id TEXT NOT NULL REFERENCES conversations(id) ON DELETE CASCADE,
                project_path TEXT NOT NULL,
                title TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'proposed'
                    CHECK (status IN ('proposed', 'approved', 'rejected', 'applied', 'failed', 'rolled_back')),
                initiated_by TEXT NOT NULL DEFAULT 'local_user',
                created_at TEXT NOT NULL,
                updated_at TEXT NOT NULL,
                applied_at TEXT,
                error TEXT
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS change_operations (
                id TEXT PRIMARY KEY,
                proposal_id TEXT NOT NULL REFERENCES change_proposals(id) ON DELETE CASCADE,
                tool_call_id TEXT NOT NULL,
                sequence INTEGER NOT NULL,
                operation TEXT NOT NULL
                    CHECK (operation IN ('create_file', 'edit_file', 'apply_patch', 'delete_file')),
                path TEXT NOT NULL,
                absolute_path TEXT NOT NULL,
                status TEXT NOT NULL DEFAULT 'proposed'
                    CHECK (status IN ('proposed', 'approved', 'rejected', 'applied', 'failed', 'rolled_back')),
                validation_error TEXT,
                original_content TEXT,
                proposed_content TEXT,
                original_hash TEXT,
                proposed_hash TEXT,
                original_mode INTEGER,
                original_mtime_ns INTEGER,
                applied_hash TEXT,
                created_directories_json TEXT NOT NULL DEFAULT '[]',
                diff TEXT NOT NULL DEFAULT '',
                added_lines INTEGER NOT NULL DEFAULT 0,
                removed_lines INTEGER NOT NULL DEFAULT 0,
                result_json TEXT,
                error TEXT,
                approved_at TEXT,
                applied_at TEXT,
                undone_at TEXT,
                UNIQUE (proposal_id, tool_call_id),
                UNIQUE (proposal_id, sequence)
            )
            """
        )
        connection.execute(
            """
            CREATE TABLE IF NOT EXISTS change_events (
                id INTEGER PRIMARY KEY AUTOINCREMENT,
                proposal_id TEXT NOT NULL REFERENCES change_proposals(id) ON DELETE CASCADE,
                operation_id TEXT REFERENCES change_operations(id) ON DELETE CASCADE,
                event_type TEXT NOT NULL,
                actor TEXT NOT NULL,
                details_json TEXT NOT NULL,
                created_at TEXT NOT NULL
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
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_change_proposals_project "
            "ON change_proposals(project_path, updated_at DESC)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_change_operations_proposal "
            "ON change_operations(proposal_id, sequence)"
        )
        connection.execute(
            "CREATE INDEX IF NOT EXISTS idx_change_events_proposal "
            "ON change_events(proposal_id, id)"
        )
        connection.execute("PRAGMA user_version = 2")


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
    project_path = str(project_root)
    with _connect(path) as connection:
        existing = {
            row["key"]: row["value"]
            for row in connection.execute(
                "SELECT key, value FROM app_settings "
                "WHERE key IN ('selected_project_id', 'selected_project_path')"
            ).fetchall()
        }
        project = {
            "id": (
                existing["selected_project_id"]
                if existing.get("selected_project_path") == project_path
                else str(uuid4())
            ),
            "path": project_path,
            "name": project_root.name or project_path,
        }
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
    change_tools = {"create_file", "edit_file", "apply_patch", "delete_file"}
    missing: list[tuple[str, str | None]] = []
    missing_ids: set[str] = set()
    for row in rows:
        message = json.loads(row["message_json"])
        for tool_call in message.get("tool_calls", []):
            call_id = tool_call.get("id")
            name = tool_call.get("name")
            function = tool_call.get("function")
            if not name and isinstance(function, dict):
                name = function.get("name")
            if isinstance(call_id, str) and call_id not in responded and call_id not in missing_ids:
                missing_ids.add(call_id)
                missing.append((call_id, name))
    for call_id, tool_name in missing:
        sequence = connection.execute(
            "SELECT COALESCE(MAX(sequence), 0) + 1 FROM conversation_messages WHERE conversation_id = ?",
            (conversation_id,),
        ).fetchone()[0]
        error = "Tool execution was interrupted before a result was saved."
        if tool_name in change_tools:
            proposal = connection.execute(
                "SELECT p.status FROM change_proposals p "
                "JOIN change_operations o ON o.proposal_id = p.id "
                "WHERE o.tool_call_id = ? LIMIT 1",
                (call_id,),
            ).fetchone()
            status = proposal["status"] if proposal is not None else None
            if status is not None:
                error = (
                    "This was interrupted before a result was saved, but a change proposal "
                    f"for this call exists with status '{status}'. "
                    "Check change history before re-proposing."
                )
        message = {
            "role": "tool",
            "tool_call_id": call_id,
            "content": json.dumps(
                {
                    "ok": False,
                    "code": "interrupted",
                    "error": error,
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


def get_conversation_metadata(path: Path, conversation_id: str) -> dict[str, Any] | None:
    with _connect(path) as connection:
        row = connection.execute(
            "SELECT id, project_path, project_name, provider_id, model_id, status "
            "FROM conversations WHERE id = ?",
            (conversation_id,),
        ).fetchone()
    return dict(row) if row else None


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


def _record_change_event(
    connection: sqlite3.Connection,
    proposal_id: str,
    operation_id: str | None,
    event_type: str,
    actor: str,
    details: dict[str, Any],
) -> None:
    connection.execute(
        """
        INSERT INTO change_events (
            proposal_id, operation_id, event_type, actor, details_json, created_at
        ) VALUES (?, ?, ?, ?, ?, ?)
        """,
        (
            proposal_id,
            operation_id,
            event_type,
            actor,
            json.dumps(details, ensure_ascii=False, separators=(",", ":")),
            _now(),
        ),
    )


def record_change_event(
    path: Path,
    proposal_id: str,
    operation_id: str | None,
    event_type: str,
    actor: str,
    details: dict[str, Any],
) -> None:
    with _connect(path) as connection:
        _record_change_event(
            connection,
            proposal_id,
            operation_id,
            event_type,
            actor,
            details,
        )


def _refresh_change_proposal_status(connection: sqlite3.Connection, proposal_id: str) -> str:
    rows = connection.execute(
        "SELECT status FROM change_operations WHERE proposal_id = ? ORDER BY sequence",
        (proposal_id,),
    ).fetchall()
    statuses = [row["status"] for row in rows]
    if "proposed" in statuses:
        status = "proposed"
    elif "approved" in statuses:
        status = "approved"
    elif "failed" in statuses:
        status = "failed"
    elif "applied" in statuses:
        status = "applied"
    elif statuses and all(entry == "rolled_back" for entry in statuses):
        status = "rolled_back"
    else:
        status = "rejected"
    now = _now()
    connection.execute(
        """
        UPDATE change_proposals
        SET status = ?, updated_at = ?,
            applied_at = CASE WHEN ? = 'applied' THEN COALESCE(applied_at, ?) ELSE applied_at END
        WHERE id = ?
        """,
        (status, now, status, now, proposal_id),
    )
    return status


def create_change_proposal(
    path: Path,
    conversation_id: str,
    project_path: str,
    operations: list[dict[str, Any]],
) -> dict[str, Any]:
    proposal_id = str(uuid4())
    timestamp = _now()
    operation_ids: list[str] = []
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            INSERT INTO change_proposals (
                id, conversation_id, project_path, title, status, initiated_by,
                created_at, updated_at
            ) VALUES (?, ?, ?, 'AI proposed changes', 'proposed', 'local_user', ?, ?)
            """,
            (proposal_id, conversation_id, project_path, timestamp, timestamp),
        )
        for sequence, operation in enumerate(operations, 1):
            operation_id = str(uuid4())
            operation_ids.append(operation_id)
            status = "failed" if operation.get("validation_error") else "proposed"
            connection.execute(
                """
                INSERT INTO change_operations (
                    id, proposal_id, tool_call_id, sequence, operation, path, absolute_path,
                    status, validation_error, original_content, proposed_content, original_hash,
                    proposed_hash, original_mode, original_mtime_ns, applied_hash,
                    created_directories_json, diff, added_lines, removed_lines
                ) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    operation_id,
                    proposal_id,
                    operation["tool_call_id"],
                    sequence,
                    operation["operation"],
                    operation["path"],
                    operation["absolute_path"],
                    status,
                    operation.get("validation_error"),
                    operation.get("original_content"),
                    operation.get("proposed_content"),
                    operation.get("original_hash"),
                    operation.get("proposed_hash"),
                    operation.get("original_mode"),
                    operation.get("original_mtime_ns"),
                    operation.get("applied_hash"),
                    json.dumps(operation.get("created_directories", [])),
                    operation.get("diff", ""),
                    operation.get("added_lines", 0),
                    operation.get("removed_lines", 0),
                ),
            )
            _record_change_event(
                connection,
                proposal_id,
                operation_id,
                "proposed",
                "local_user",
                {
                    "operation": operation["operation"],
                    "path": operation["path"],
                    "validation_error": operation.get("validation_error"),
                },
            )
            if operation.get("validation_error"):
                _record_change_event(
                    connection,
                    proposal_id,
                    operation_id,
                    "validation_failed",
                    "system",
                    {
                        "operation": operation["operation"],
                        "path": operation["path"],
                        "validation_error": operation.get("validation_error"),
                    },
                )
        _refresh_change_proposal_status(connection, proposal_id)
    result = get_change_proposal(path, proposal_id)
    if result is None:
        raise RuntimeError("The newly created change proposal could not be retrieved.")
    return result


def _change_operation(row: sqlite3.Row) -> dict[str, Any]:
    operation = dict(row)
    operation["created_directories"] = json.loads(operation.pop("created_directories_json"))
    result = operation.get("result_json")
    operation["result"] = json.loads(result) if result is not None else None
    operation.pop("result_json")
    return operation


def get_change_proposal(path: Path, proposal_id: str) -> dict[str, Any] | None:
    with _connect(path) as connection:
        proposal = connection.execute(
            "SELECT * FROM change_proposals WHERE id = ?",
            (proposal_id,),
        ).fetchone()
        if proposal is None:
            return None
        operations = connection.execute(
            "SELECT * FROM change_operations WHERE proposal_id = ? ORDER BY sequence",
            (proposal_id,),
        ).fetchall()
        events = connection.execute(
            "SELECT id, operation_id, event_type, actor, details_json, created_at "
            "FROM change_events WHERE proposal_id = ? ORDER BY id",
            (proposal_id,),
        ).fetchall()
    return {
        "proposal": dict(proposal),
        "operations": [_change_operation(row) for row in operations],
        "events": [
            {
                **{key: row[key] for key in ("id", "operation_id", "event_type", "actor", "created_at")},
                "details": json.loads(row["details_json"]),
            }
            for row in events
        ],
    }


def list_change_proposals(
    path: Path,
    *,
    project_path: str | None = None,
    conversation_id: str | None = None,
) -> list[dict[str, Any]]:
    conditions: list[str] = []
    values: list[str] = []
    if project_path is not None:
        conditions.append("project_path = ?")
        values.append(project_path)
    if conversation_id is not None:
        conditions.append("conversation_id = ?")
        values.append(conversation_id)
    where = f"WHERE {' AND '.join(conditions)}" if conditions else ""
    with _connect(path) as connection:
        rows = connection.execute(
            f"""
            SELECT id, conversation_id, project_path, title, status, initiated_by,
                   created_at, updated_at, applied_at, error
            FROM change_proposals {where}
            ORDER BY updated_at DESC
            """,
            values,
        ).fetchall()
    return [dict(row) for row in rows]


def transition_change_operations(
    path: Path,
    proposal_id: str,
    operation_ids: list[str],
    *,
    expected_status: str,
    new_status: str,
    actor: str,
    errors: dict[str, str] | None = None,
) -> bool:
    if not operation_ids:
        return False
    timestamp = _now()
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        rows = connection.execute(
            f"SELECT id, status, validation_error FROM change_operations "
            f"WHERE proposal_id = ? AND id IN ({','.join('?' for _ in operation_ids)})",
            [proposal_id, *operation_ids],
        ).fetchall()
        if len(rows) != len(set(operation_ids)):
            return False
        if any(row["status"] != expected_status for row in rows):
            return False
        if new_status == "approved" and any(row["validation_error"] for row in rows):
            return False
        for row in rows:
            operation_id = row["id"]
            error = (errors or {}).get(operation_id)
            connection.execute(
                """
                UPDATE change_operations
                SET status = ?, error = ?, approved_at = CASE WHEN ? = 'approved' THEN ? ELSE approved_at END
                WHERE id = ? AND proposal_id = ?
                """,
                (new_status, error, new_status, timestamp, operation_id, proposal_id),
            )
            _record_change_event(
                connection,
                proposal_id,
                operation_id,
                new_status,
                actor,
                {"error": error} if error else {},
            )
        _refresh_change_proposal_status(connection, proposal_id)
    return True


def record_change_application(
    path: Path,
    proposal_id: str,
    operations: list[dict[str, Any]],
    *,
    actor: str,
) -> None:
    timestamp = _now()
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        for operation in operations:
            status = operation["status"]
            error = operation.get("error")
            connection.execute(
                """
                UPDATE change_operations
                SET status = ?, applied_hash = ?, created_directories_json = ?,
                    result_json = ?, error = ?, applied_at = CASE WHEN ? = 'applied' THEN ? ELSE applied_at END
                WHERE id = ? AND proposal_id = ?
                """,
                (
                    status,
                    operation.get("applied_hash"),
                    json.dumps(operation.get("created_directories", [])),
                    json.dumps(operation.get("result"), ensure_ascii=False)
                    if operation.get("result") is not None
                    else None,
                    error,
                    status,
                    timestamp,
                    operation["id"],
                    proposal_id,
                ),
            )
            _record_change_event(
                connection,
                proposal_id,
                operation["id"],
                status,
                actor,
                {"error": error} if error else {"applied_hash": operation.get("applied_hash")},
            )
        _refresh_change_proposal_status(connection, proposal_id)


def record_change_undo(
    path: Path,
    proposal_id: str,
    operation_id: str,
    *,
    actor: str,
    success: bool,
    error: str | None = None,
) -> None:
    timestamp = _now()
    status = "rolled_back" if success else "applied"
    event_type = "rolled_back" if success else "undo_failed"
    with _connect(path) as connection:
        connection.execute("BEGIN IMMEDIATE")
        connection.execute(
            """
            UPDATE change_operations
            SET status = ?, error = ?, undone_at = CASE WHEN ? = 1 THEN ? ELSE undone_at END
            WHERE id = ? AND proposal_id = ?
            """,
            (status, error, int(success), timestamp, operation_id, proposal_id),
        )
        _record_change_event(
            connection,
            proposal_id,
            operation_id,
            event_type,
            actor,
            {"error": error} if error else {},
        )
        _refresh_change_proposal_status(connection, proposal_id)
