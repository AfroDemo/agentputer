import logging
import sqlite3
from contextlib import asynccontextmanager
from pathlib import Path
from typing import Literal
from uuid import UUID

from fastapi import FastAPI, HTTPException, Query, Request
from fastapi.responses import FileResponse
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ConfigDict, Field, model_validator
from starlette.middleware.trustedhost import TrustedHostMiddleware

from app.config import ModelOption, configured_models, database_path
from app.database import initialize_database, list_requests, save_request

logger = logging.getLogger("puter_ai_coding_lab")
STATIC_DIR = Path(__file__).parent / "static"


class RequestLog(BaseModel):
    model_config = ConfigDict(extra="forbid")

    request_id: UUID
    model: str = Field(min_length=1, max_length=160)
    duration_ms: int = Field(ge=0, le=86_400_000)
    success: bool
    prompt_chars: int = Field(ge=0, le=100_000)
    response_chars: int = Field(ge=0, le=1_000_000)
    error_code: Literal["authentication", "network", "provider", "cancelled", "unknown"] | None = None

    @model_validator(mode="after")
    def validate_error_state(self) -> "RequestLog":
        if self.success and self.error_code is not None:
            raise ValueError("Successful requests cannot include an error code.")
        if not self.success and self.error_code is None:
            raise ValueError("Failed requests must include an error code.")
        return self


def create_app(
    *,
    models: tuple[ModelOption, ...] | None = None,
    db_path: Path | None = None,
) -> FastAPI:
    selected_models = models if models is not None else configured_models()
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
    application.state.models = selected_models
    application.state.db_path = selected_db
    application.add_middleware(
        TrustedHostMiddleware,
        allowed_hosts=["localhost", "127.0.0.1"],
    )
    application.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")

    @application.get("/api/health")
    def health() -> dict[str, str]:
        return {"status": "ok"}

    @application.get("/api/config")
    def config() -> dict[str, list[dict[str, str]]]:
        return {
            "models": [{"label": model.label, "id": model.id} for model in selected_models]
        }

    @application.post("/api/requests", status_code=201)
    def record_request(entry: RequestLog, request: Request) -> dict[str, object]:
        model_ids = {model.id for model in request.app.state.models}
        if entry.model not in model_ids:
            raise HTTPException(status_code=422, detail="Model is not in the configured model list.")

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
