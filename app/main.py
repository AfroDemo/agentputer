import logging
import json
import shutil
import sqlite3
import subprocess
import threading
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID, uuid4
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import database_path, maximum_file_size
from app.database import (
    clear_last_active_conversation,
    create_change_proposal,
    get_change_proposal,
    get_conversation_metadata,
    get_selected_project,
    get_conversation,
    get_last_active_conversation_id,
    initialize_database,
    create_conversation,
    delete_conversation,
    list_conversations,
    list_change_proposals,
    list_requests,
    append_conversation_message,
    record_change_application,
    record_change_event,
    record_change_undo,
    transition_change_operations,
    rename_conversation,
    save_request,
    save_selected_project,
    update_conversation_model,
    update_conversation_status,
)
from app.filesystem import (
    ChangeBatchError,
    FileToolError,
    ProjectError,
    ProjectFilesystem,
    configured_exclusions,
    validate_project_root,
)

logger = logging.getLogger("puter_ai_coding_lab")
STATIC_DIR = Path(__file__).parent / "static"


class RequestLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    model: str = Field(
        min_length=1,
        max_length=160,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    )
    duration_ms: int = Field(ge=0, le=86_400_000)
    success: bool
    prompt_chars: int = Field(ge=0, le=1_000_000)
    response_chars: int = Field(ge=0, le=1_000_000)
    error_code: Literal["authentication", "network", "provider", "cancelled", "unknown"] | None = None

    @model_validator(mode="after")
    def validate_error_state(self) -> "RequestLog":
        if self.success and self.error_code is not None:
            raise ValueError("Successful requests cannot include an error code.")
        if not self.success and self.error_code is None:
            raise ValueError("Failed requests must include an error code.")
        return self


class ProjectSelection(BaseModel):
    model_config = ConfigDict(extra="forbid")

    path: str = Field(min_length=1, max_length=4096)


class ProjectSearch(BaseModel):
    model_config = ConfigDict(extra="forbid")

    query: str = Field(min_length=1, max_length=500)
    search_in: Literal["both", "content", "filename"] = "both"
    case_sensitive: bool = True
    extensions: list[str] = Field(default_factory=list, max_length=20)


class ToolExecution(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: UUID
    name: str = Field(min_length=1, max_length=80)
    arguments: dict[str, Any] = Field(max_length=20)


class ConversationCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    provider_id: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")
    model_id: str = Field(min_length=1, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")


class ConversationUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    title: str | None = Field(default=None, max_length=120)
    provider_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    )
    model_id: str | None = Field(
        default=None,
        min_length=1,
        max_length=200,
        pattern=r"^[^\x00-\x1f\x7f]+$",
    )

    @model_validator(mode="after")
    def validate_update(self) -> "ConversationUpdate":
        if self.title is None and self.provider_id is None and self.model_id is None:
            raise ValueError("Provide a title or a complete provider/model selection.")
        if (self.provider_id is None) != (self.model_id is None):
            raise ValueError("Provider and model identifiers must be updated together.")
        if self.title is not None and not self.title.strip():
            raise ValueError("Conversation titles cannot be empty.")
        if self.title is not None and any(ord(char) < 32 or ord(char) == 127 for char in self.title):
            raise ValueError("Conversation titles cannot contain control characters.")
        return self


class ConversationMessageWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")

    message_id: UUID
    message: dict[str, Any] = Field(min_length=1, max_length=32)
    complete: bool = True
    revision: int = Field(default=0, ge=0)
    provider_id: str | None = Field(default=None, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")
    model_id: str | None = Field(default=None, max_length=200, pattern=r"^[^\x00-\x1f\x7f]+$")

    @model_validator(mode="after")
    def validate_message_size(self) -> "ConversationMessageWrite":
        if len(json.dumps(self.message, ensure_ascii=False)) > 650_000:
            raise ValueError("Conversation messages cannot exceed 650,000 characters.")
        return self


class ConversationStatusUpdate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    status: Literal["idle", "running", "interrupted"]


class EditToolCall(BaseModel):
    model_config = ConfigDict(extra="forbid")

    tool_call_id: str = Field(min_length=1, max_length=128, pattern=r"^[^\x00-\x1f\x7f]+$")
    name: Literal["create_file", "edit_file", "apply_patch", "delete_file"]
    arguments: dict[str, Any] = Field(max_length=8)


class ChangeProposalCreate(BaseModel):
    model_config = ConfigDict(extra="forbid")

    project_id: UUID
    conversation_id: UUID
    operations: list[EditToolCall] = Field(min_length=1, max_length=8)

    @model_validator(mode="after")
    def validate_proposal(self) -> "ChangeProposalCreate":
        call_ids = [operation.tool_call_id for operation in self.operations]
        if len(set(call_ids)) != len(call_ids):
            raise ValueError("Tool call IDs in a proposal must be unique.")
        if len(json.dumps([operation.model_dump() for operation in self.operations], ensure_ascii=False)) > 1_000_000:
            raise ValueError("A proposal cannot exceed 1,000,000 characters.")
        return self


def create_app(
    *,
    db_path: Path | None = None,
) -> FastAPI:
    selected_db = db_path if db_path is not None else database_path()

    @asynccontextmanager
    async def lifespan(_: FastAPI):
        initialize_database(selected_db)
        yield

    application = FastAPI(
        title="Puter AI Coding Lab",
        version="0.1.0",
        docs_url=None,
        redoc_url=None,
        lifespan=lifespan,
    )
    application.state.db_path = selected_db
    change_apply_lock = threading.RLock()
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1"],
    )
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.middleware("http")
    async def enforce_same_origin_for_writes(request: Request, call_next):
        origin = request.headers.get("origin")
        if request.method in {"POST", "PUT", "PATCH", "DELETE"} and origin:
            parsed_origin = urlsplit(origin)
            host = request.headers.get("host", "")
            if (
                parsed_origin.scheme != "http"
                or parsed_origin.netloc.casefold() != host.casefold()
                or parsed_origin.username is not None
                or parsed_origin.password is not None
            ):
                return JSONResponse(
                    status_code=403,
                    content={"detail": "Cross-origin writes are not allowed."},
                )
        return await call_next(request)

    def selected_project(
        request: Request,
        expected_id: UUID | None = None,
    ) -> tuple[dict[str, str], ProjectFilesystem]:
        project = get_selected_project(request.app.state.db_path)
        if project is None:
            raise HTTPException(status_code=409, detail="Select a project directory first.")
        if expected_id is not None and project["id"] != str(expected_id):
            raise HTTPException(status_code=409, detail="The selected project changed. Reload the project context.")
        try:
            root = validate_project_root(project["path"])
        except ProjectError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if str(root) != project["path"]:
            raise HTTPException(status_code=409, detail="The selected project path changed; select it again.")
        filesystem = filesystem_for_root(root)
        return project, filesystem

    def filesystem_for_root(root: Path) -> ProjectFilesystem:
        return ProjectFilesystem(
            root,
            exclusions=configured_exclusions(),
            max_file_size=maximum_file_size(),
            protected_paths=(STATIC_DIR.parent.parent, database_path().parent),
        )

    def require_browser_action(request: Request) -> None:
        origin = request.headers.get("origin")
        host = request.headers.get("host", "")
        parsed_origin = urlsplit(origin or "")
        if (
            parsed_origin.scheme != "http"
            or parsed_origin.netloc.casefold() != host.casefold()
            or parsed_origin.username is not None
            or parsed_origin.password is not None
        ):
            raise HTTPException(status_code=403, detail="A same-origin browser action is required.")

    def proposal_filesystem(
        request: Request,
        proposal: dict[str, Any],
    ) -> ProjectFilesystem:
        selected = get_selected_project(request.app.state.db_path)
        if selected is None or selected["path"] != proposal["proposal"]["project_path"]:
            raise HTTPException(status_code=409, detail="Open the proposal's project before applying changes.")
        try:
            root = validate_project_root(selected["path"])
        except ProjectError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if str(root) != proposal["proposal"]["project_path"]:
            raise HTTPException(status_code=409, detail="The proposal project path has changed.")
        return filesystem_for_root(root)

    def load_proposal(proposal_id: str, request: Request) -> dict[str, Any]:
        proposal = get_change_proposal(request.app.state.db_path, proposal_id)
        if proposal is None:
            raise HTTPException(status_code=404, detail="Change proposal not found.")
        return proposal

    def apply_proposal_operations(
        request: Request,
        proposal_id: str,
        operation_ids: list[str],
    ) -> dict[str, Any]:
        with change_apply_lock:
            proposal = load_proposal(proposal_id, request)
            filesystem = proposal_filesystem(request, proposal)
            selected = [
                operation
                for operation in proposal["operations"]
                if operation["id"] in operation_ids
            ]
            if len(selected) != len(set(operation_ids)):
                raise HTTPException(status_code=404, detail="A change operation was not found.")
            if any(operation["validation_error"] for operation in selected):
                raise HTTPException(
                    status_code=409,
                    detail="One or more operations failed validation and cannot be approved.",
                )
            if any(operation["status"] in {"rejected", "failed", "rolled_back"} for operation in selected):
                raise HTTPException(status_code=409, detail="This operation is no longer awaiting approval.")
            already_applied = [operation for operation in selected if operation["status"] == "applied"]
            if already_applied:
                if len(already_applied) == len(selected):
                    return load_proposal(proposal_id, request)
                raise HTTPException(status_code=409, detail="Some selected operations were already applied.")

            pending_ids = [
                operation["id"] for operation in selected if operation["status"] == "proposed"
            ]
            if pending_ids and not transition_change_operations(
                request.app.state.db_path,
                proposal_id,
                pending_ids,
                expected_status="proposed",
                new_status="approved",
                actor="local_user",
            ):
                raise HTTPException(status_code=409, detail="The proposal changed while it was being reviewed.")
            proposal = load_proposal(proposal_id, request)
            selected = [
                operation
                for operation in proposal["operations"]
                if operation["id"] in operation_ids
            ]

            recovered: list[dict[str, Any]] = []
            pending: list[dict[str, Any]] = []
            for operation in selected:
                if operation["status"] == "approved" and filesystem.proposal_is_applied(operation):
                    operation["status"] = "applied"
                    operation["applied_hash"] = operation["proposed_hash"]
                    operation["result"] = {"recovered_after_restart": True}
                    recovered.append(operation)
                else:
                    pending.append(operation)
            try:
                applied = filesystem.apply_changes(pending) if pending else []
                applied.extend(recovered)
            except FileToolError as exc:
                failed_path = exc.failed_path if isinstance(exc, ChangeBatchError) else None
                rolled_back_paths = exc.rolled_back_paths if isinstance(exc, ChangeBatchError) else []
                statuses: list[dict[str, Any]] = []
                for operation in pending:
                    path = operation["path"]
                    if failed_path == path:
                        status = "failed"
                    elif path in rolled_back_paths:
                        status = "rolled_back"
                    else:
                        status = "failed"
                    statuses.append(
                        {
                            **operation,
                            "status": status,
                            "error": str(exc),
                            "result": {"ok": False, "code": exc.code, "error": str(exc)},
                        }
                    )
                for operation in reversed(recovered):
                    try:
                        filesystem.undo_change(operation)
                        statuses.append(
                            {
                                **operation,
                                "status": "rolled_back",
                                "error": str(exc),
                                "result": {"ok": False, "code": exc.code, "error": str(exc)},
                            }
                        )
                    except FileToolError as rollback_error:
                        statuses.append(
                            {
                                **operation,
                                "status": "failed",
                                "error": f"{exc}; rollback failed: {rollback_error}",
                                "result": {
                                    "ok": False,
                                    "code": "rollback_failed",
                                    "error": f"{exc}; rollback failed: {rollback_error}",
                                },
                            }
                        )
                if statuses:
                    record_change_application(
                        request.app.state.db_path,
                        proposal_id,
                        statuses,
                        actor="local_user",
                    )
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            for operation in applied:
                operation["result"] = {
                    "ok": True,
                    "operation": operation["operation"],
                    "path": operation["path"],
                    "status": "applied",
                }
            try:
                record_change_application(
                    request.app.state.db_path,
                    proposal_id,
                    applied,
                    actor="local_user",
                )
            except sqlite3.Error as exc:
                statuses: list[dict[str, Any]] = []
                rollback_errors: list[str] = []
                for operation in reversed(applied):
                    try:
                        filesystem.undo_change(operation)
                        statuses.append(
                            {
                                **operation,
                                "status": "rolled_back",
                                "error": "The audit record could not be committed.",
                            }
                        )
                    except FileToolError as rollback_error:
                        rollback_errors.append(f"{operation['path']}: {rollback_error}")
                        statuses.append(
                            {
                                **operation,
                                "status": "failed",
                                "error": f"Audit persistence failed; rollback failed: {rollback_error}",
                            }
                        )
                try:
                    record_change_application(
                        request.app.state.db_path,
                        proposal_id,
                        statuses,
                        actor="local_user",
                    )
                except sqlite3.Error:
                    logger.exception("Could not persist change rollback status after audit failure.")
                detail = "The change audit could not be saved; applied files were rolled back."
                if rollback_errors:
                    detail += f" Rollback failures: {'; '.join(rollback_errors)}"
                logger.exception("Could not persist approved change operations.")
                raise HTTPException(status_code=500, detail=detail) from exc
            return load_proposal(proposal_id, request)

    @application.get("/api/project")
    def current_project(request: Request) -> dict[str, object]:
        project = get_selected_project(request.app.state.db_path)
        if project is None:
            return {"project": None}
        try:
            root = validate_project_root(project["path"])
            available = str(root) == project["path"]
        except ProjectError:
            available = False
        return {
            "project": {
                **project,
                "available": available,
            }
        }

    @application.post("/api/project", status_code=200)
    def select_project(selection: ProjectSelection, request: Request) -> dict[str, object]:
        try:
            root = validate_project_root(selection.path)
        except ProjectError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        project = save_selected_project(request.app.state.db_path, root)
        clear_last_active_conversation(request.app.state.db_path)
        return {"project": {**project, "available": True}}

    @application.post("/api/project/pick")
    def pick_project_directory() -> dict[str, object]:
        zenity = shutil.which("zenity")
        if zenity is None:
            raise HTTPException(
                status_code=503,
                detail="Native folder chooser is unavailable. Install zenity or enter the path manually.",
            )
        try:
            result = subprocess.run(
                [
                    zenity,
                    "--file-selection",
                    "--directory",
                    "--title=Choose project directory",
                    f"--filename={Path.home()}/",
                ],
                capture_output=True,
                check=False,
                text=True,
            )
        except OSError as exc:
            logger.warning("Could not start the native project folder chooser.")
            raise HTTPException(
                status_code=503,
                detail="Could not open the native folder chooser. Enter the path manually.",
            ) from exc
        if result.returncode == 1:
            return {"path": None, "cancelled": True}
        if result.returncode != 0:
            logger.warning("The native project folder chooser exited with an error.")
            raise HTTPException(
                status_code=503,
                detail="The native folder chooser failed. Enter the path manually or try again.",
            )
        selected_path = result.stdout.strip()
        if not selected_path:
            raise HTTPException(
                status_code=503,
                detail="The native folder chooser returned no directory. Enter the path manually.",
            )
        try:
            root = validate_project_root(selected_path)
        except ProjectError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        return {"path": str(root), "cancelled": False}

    def conversation_details(conversation_id: str, request: Request) -> dict[str, object]:
        data = get_conversation(request.app.state.db_path, conversation_id)
        if data is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        conversation = data["conversation"]
        project_path = conversation["project_path"]
        try:
            root = validate_project_root(project_path)
            if str(root) != project_path:
                raise ProjectError("Project path is no longer canonical.")
            project = save_selected_project(request.app.state.db_path, root)
            project_available = True
        except ProjectError:
            project = {
                "id": str(uuid4()),
                "path": project_path,
                "name": conversation["project_name"],
            }
            project_available = False
        return {
            **data,
            "conversation": conversation,
            "project": {**project, "available": project_available},
        }

    @application.get("/api/conversations")
    def conversations(request: Request) -> dict[str, object]:
        entries = list_conversations(request.app.state.db_path)
        availability: dict[str, bool] = {}
        for entry in entries:
            project_path = entry["project_path"]
            if project_path not in availability:
                try:
                    root = validate_project_root(project_path)
                    availability[project_path] = str(root) == project_path
                except ProjectError:
                    availability[project_path] = False
            entry["project_available"] = availability[project_path]
        return {
            "conversations": entries,
            "active_conversation_id": get_last_active_conversation_id(request.app.state.db_path),
        }

    @application.post("/api/conversations", status_code=201)
    def new_conversation(
        selection: ConversationCreate,
        request: Request,
    ) -> dict[str, object]:
        project = get_selected_project(request.app.state.db_path)
        if project is None:
            raise HTTPException(status_code=409, detail="Select a project before creating a conversation.")
        try:
            root = validate_project_root(project["path"])
        except ProjectError as exc:
            raise HTTPException(status_code=409, detail=str(exc)) from exc
        if str(root) != project["path"]:
            raise HTTPException(status_code=409, detail="Select the project directory again before creating a conversation.")
        conversation = create_conversation(
            request.app.state.db_path,
            str(root),
            project["name"],
            selection.provider_id,
            selection.model_id,
        )
        return {"conversation": conversation}

    @application.get("/api/conversations/active")
    def active_conversation(request: Request) -> dict[str, object]:
        conversation_id = get_last_active_conversation_id(request.app.state.db_path)
        if conversation_id is None:
            return {"conversation": None}
        return conversation_details(conversation_id, request)

    @application.get("/api/conversations/{conversation_id}")
    def open_conversation(conversation_id: UUID, request: Request) -> dict[str, object]:
        return conversation_details(str(conversation_id), request)

    @application.patch("/api/conversations/{conversation_id}")
    def update_conversation(
        conversation_id: UUID,
        update: ConversationUpdate,
        request: Request,
    ) -> dict[str, object]:
        conversation_id = str(conversation_id)
        conversation = None
        if update.title is not None:
            conversation = rename_conversation(
                request.app.state.db_path,
                conversation_id,
                update.title.strip(),
            )
        if update.provider_id is not None and update.model_id is not None:
            conversation = update_conversation_model(
                request.app.state.db_path,
                conversation_id,
                update.provider_id,
                update.model_id,
            )
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"conversation": conversation}

    @application.delete("/api/conversations/{conversation_id}")
    def remove_conversation(conversation_id: UUID, request: Request) -> dict[str, bool]:
        deleted = delete_conversation(request.app.state.db_path, str(conversation_id))
        if not deleted:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"deleted": True}

    @application.put("/api/conversations/{conversation_id}/status")
    def set_conversation_status(
        conversation_id: UUID,
        update: ConversationStatusUpdate,
        request: Request,
    ) -> dict[str, bool]:
        updated = update_conversation_status(
            request.app.state.db_path,
            str(conversation_id),
            update.status,
        )
        if not updated:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"updated": True}

    @application.put("/api/conversations/{conversation_id}/messages")
    def save_conversation_message(
        conversation_id: UUID,
        message: ConversationMessageWrite,
        request: Request,
    ) -> dict[str, object]:
        try:
            saved = append_conversation_message(
                request.app.state.db_path,
                str(conversation_id),
                str(message.message_id),
                message.message,
                complete=message.complete,
                revision=message.revision,
                provider_id=message.provider_id,
                model_id=message.model_id,
            )
        except ValueError as exc:
            raise HTTPException(status_code=422, detail=str(exc)) from exc
        if saved is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        return {"message": saved}

    @application.post("/api/change-proposals", status_code=201)
    def propose_project_changes(
        body: ChangeProposalCreate,
        request: Request,
    ) -> dict[str, Any]:
        require_browser_action(request)
        project, filesystem = selected_project(request, body.project_id)
        conversation = get_conversation_metadata(
            request.app.state.db_path,
            str(body.conversation_id),
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="Conversation not found.")
        if conversation["project_path"] != project["path"]:
            raise HTTPException(status_code=409, detail="The conversation belongs to a different project.")

        operations: list[dict[str, Any]] = []
        for requested in body.operations:
            try:
                operation = filesystem.propose_change(requested.name, requested.arguments)
            except FileToolError as exc:
                raw_path = requested.arguments.get("path")
                path = raw_path[:4096] if isinstance(raw_path, str) else "(invalid path)"
                operation = {
                    "operation": requested.name,
                    "path": path,
                    "absolute_path": "",
                    "status": "proposed",
                    "validation_error": str(exc),
                    "original_content": None,
                    "proposed_content": None,
                    "original_hash": None,
                    "proposed_hash": None,
                    "original_mode": None,
                    "original_mtime_ns": None,
                    "applied_hash": None,
                    "created_directories": [],
                    "diff": "",
                    "added_lines": 0,
                    "removed_lines": 0,
                }
            operation["tool_call_id"] = requested.tool_call_id
            operations.append(operation)

        proposal = create_change_proposal(
            request.app.state.db_path,
            str(body.conversation_id),
            project["path"],
            operations,
        )
        return proposal

    @application.get("/api/change-proposals")
    def change_proposal_history(
        request: Request,
        conversation_id: UUID | None = Query(default=None),
    ) -> dict[str, list[dict[str, Any]]]:
        if conversation_id is not None:
            conversation = get_conversation_metadata(
                request.app.state.db_path,
                str(conversation_id),
            )
            if conversation is None:
                raise HTTPException(status_code=404, detail="Conversation not found.")
            project_path = conversation["project_path"]
            proposals = list_change_proposals(
                request.app.state.db_path,
                project_path=project_path,
                conversation_id=str(conversation_id),
            )
        else:
            project = get_selected_project(request.app.state.db_path)
            if project is None:
                return {"proposals": []}
            proposals = list_change_proposals(
                request.app.state.db_path,
                project_path=project["path"],
            )
        return {"proposals": proposals}

    @application.get("/api/change-proposals/{proposal_id}")
    def change_proposal_details(
        proposal_id: UUID,
        request: Request,
    ) -> dict[str, Any]:
        proposal = load_proposal(str(proposal_id), request)
        conversation = get_conversation_metadata(
            request.app.state.db_path,
            proposal["proposal"]["conversation_id"],
        )
        if conversation is None:
            raise HTTPException(status_code=404, detail="The proposal's conversation no longer exists.")
        return proposal

    @application.post("/api/change-proposals/{proposal_id}/approve")
    def approve_all_changes(
        proposal_id: UUID,
        request: Request,
    ) -> dict[str, Any]:
        require_browser_action(request)
        proposal = load_proposal(str(proposal_id), request)
        operations = proposal["operations"]
        if not operations or any(operation["status"] != "proposed" for operation in operations):
            raise HTTPException(
                status_code=409,
                detail="Approve all is available only while every operation is awaiting review.",
            )
        if any(operation["validation_error"] for operation in operations):
            raise HTTPException(
                status_code=409,
                detail="Approve all is unavailable because at least one operation failed validation.",
            )
        return apply_proposal_operations(
            request,
            str(proposal_id),
            [operation["id"] for operation in operations],
        )

    @application.post("/api/change-proposals/{proposal_id}/operations/{operation_id}/approve")
    def approve_one_change(
        proposal_id: UUID,
        operation_id: UUID,
        request: Request,
    ) -> dict[str, Any]:
        require_browser_action(request)
        return apply_proposal_operations(
            request,
            str(proposal_id),
            [str(operation_id)],
        )

    @application.post("/api/change-proposals/{proposal_id}/operations/{operation_id}/reject")
    def reject_one_change(
        proposal_id: UUID,
        operation_id: UUID,
        request: Request,
    ) -> dict[str, Any]:
        require_browser_action(request)
        with change_apply_lock:
            proposal = load_proposal(str(proposal_id), request)
            operation = next(
                (item for item in proposal["operations"] if item["id"] == str(operation_id)),
                None,
            )
            if operation is None:
                raise HTTPException(status_code=404, detail="Change operation not found.")
            if operation["status"] not in {"proposed", "approved"}:
                raise HTTPException(status_code=409, detail="This operation can no longer be rejected.")
            if not transition_change_operations(
                request.app.state.db_path,
                str(proposal_id),
                [str(operation_id)],
                expected_status=operation["status"],
                new_status="rejected",
                actor="local_user",
            ):
                raise HTTPException(status_code=409, detail="This operation is no longer awaiting review.")
            return load_proposal(str(proposal_id), request)

    @application.post("/api/change-proposals/{proposal_id}/operations/{operation_id}/undo")
    def undo_project_change(
        proposal_id: UUID,
        operation_id: UUID,
        request: Request,
    ) -> dict[str, Any]:
        require_browser_action(request)
        with change_apply_lock:
            proposal = load_proposal(str(proposal_id), request)
            filesystem = proposal_filesystem(request, proposal)
            operation = next(
                (item for item in proposal["operations"] if item["id"] == str(operation_id)),
                None,
            )
            if operation is None:
                raise HTTPException(status_code=404, detail="Change operation not found.")
            if operation["status"] != "applied":
                raise HTTPException(status_code=409, detail="Only applied changes can be undone.")
            record_change_event(
                request.app.state.db_path,
                str(proposal_id),
                str(operation_id),
                "undo_requested",
                "local_user",
                {},
            )
            try:
                filesystem.undo_change(operation)
            except FileToolError as exc:
                record_change_undo(
                    request.app.state.db_path,
                    str(proposal_id),
                    str(operation_id),
                    actor="local_user",
                    success=False,
                    error=str(exc),
                )
                raise HTTPException(status_code=409, detail=str(exc)) from exc
            try:
                record_change_undo(
                    request.app.state.db_path,
                    str(proposal_id),
                    str(operation_id),
                    actor="local_user",
                    success=True,
                )
            except sqlite3.Error as exc:
                rollback_error = None
                try:
                    filesystem.apply_changes([{**operation, "status": "approved"}])
                except FileToolError as apply_error:
                    rollback_error = str(apply_error)
                try:
                    record_change_undo(
                        request.app.state.db_path,
                        str(proposal_id),
                        str(operation_id),
                        actor="local_user",
                        success=False,
                        error=(
                            "Undo was reversed because the audit record could not be saved."
                            if rollback_error is None
                            else f"Audit persistence failed; undo reversal failed: {rollback_error}"
                        ),
                    )
                except sqlite3.Error:
                    logger.exception("Could not persist undo recovery status.")
                if rollback_error is not None:
                    raise HTTPException(
                        status_code=500,
                        detail=f"Undo audit failed and restoring the applied file state also failed: {rollback_error}",
                    ) from exc
                logger.exception("Could not persist undo audit; restored the applied file state.")
                raise HTTPException(
                    status_code=500,
                    detail="Undo was reversed because its audit record could not be saved.",
                ) from exc
            return load_proposal(str(proposal_id), request)

    @application.get("/api/project/tree")
    def project_directory(
        request: Request,
        path: str = Query(default="", max_length=4096),
    ) -> dict[str, object]:
        _, filesystem = selected_project(request)
        try:
            return filesystem.list_directory(path)
        except FileToolError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.get("/api/project/file")
    def project_file(
        request: Request,
        path: str = Query(min_length=1, max_length=4096),
    ) -> dict[str, object]:
        _, filesystem = selected_project(request)
        try:
            return filesystem.read_file(path)
        except FileToolError as exc:
            status_code = 413 if exc.code == "file_too_large" else 400
            raise HTTPException(status_code=status_code, detail=str(exc)) from exc

    @application.post("/api/project/search")
    def project_search(search: ProjectSearch, request: Request) -> dict[str, object]:
        _, filesystem = selected_project(request)
        try:
            return filesystem.search_files(
                search.query,
                search_in=search.search_in,
                case_sensitive=search.case_sensitive,
                extensions=search.extensions,
            )
        except FileToolError as exc:
            raise HTTPException(status_code=400, detail=str(exc)) from exc

    @application.post("/api/tools/execute")
    def execute_tool(execution: ToolExecution, request: Request) -> dict[str, object]:
        _, filesystem = selected_project(request, execution.project_id)
        try:
            result = filesystem.execute_tool(execution.name, execution.arguments)
        except FileToolError as exc:
            return {"ok": False, "error": str(exc), "code": exc.code}
        return {"ok": True, "result": result}

    @application.post("/api/requests", status_code=201)
    def record_request(entry: RequestLog, request: Request) -> dict[str, object]:
        payload = entry.model_dump()
        payload["request_id"] = str(entry.request_id)
        try:
            save_request(request.app.state.db_path, payload)
        except sqlite3.IntegrityError as exc:
            raise HTTPException(status_code=409, detail="Request ID has already been recorded.") from exc

        logger.info(
            "AI request completed model=%s duration_ms=%d success=%s error_code=%s",
            entry.model,
            entry.duration_ms,
            entry.success,
            entry.error_code or "-",
        )
        return {"recorded": True}

    @application.get("/api/requests")
    def request_history(
        request: Request,
        limit: int = Query(default=30, ge=1, le=100),
    ) -> dict[str, list[dict[str, object]]]:
        return {"requests": list_requests(request.app.state.db_path, limit)}

    @application.get("/")
    def dashboard() -> FileResponse:
        return FileResponse(STATIC_DIR / "index.html")

    return application


app = create_app()
