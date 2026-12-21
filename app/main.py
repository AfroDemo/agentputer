import logging
import shutil
import sqlite3
import subprocess
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Any, Literal
from uuid import UUID
from urllib.parse import urlsplit

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse, JSONResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import database_path, maximum_file_size
from app.database import (
    get_selected_project,
    initialize_database,
    list_requests,
    save_request,
    save_selected_project,
)
from app.filesystem import (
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
        filesystem = ProjectFilesystem(
            root,
            exclusions=configured_exclusions(),
            max_file_size=maximum_file_size(),
        )
        return project, filesystem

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
