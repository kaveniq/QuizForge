import json
import logging
from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
from logging.handlers import RotatingFileHandler
from pathlib import PurePosixPath
from tempfile import TemporaryFile
from traceback import walk_tb

from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse, Response
from fastapi.staticfiles import StaticFiles
from sqlalchemy.engine import Engine
from starlette.exceptions import HTTPException
from starlette.middleware.base import RequestResponseEndpoint
from starlette.types import Scope

from quizforge import __version__
from quizforge.api import answers, assets, banks, documents, issues, mcp, questions, records, tutor
from quizforge.config import Settings, load_settings
from quizforge.domain.schemas import ErrorInfo, ErrorResponse, HealthResponse
from quizforge.errors import ErrorCode, QuizForgeError
from quizforge.persistence.database import (
    SessionLocal,
    create_database_engine,
    create_session_factory,
    engine,
    verify_database,
)
from quizforge.persistence.models import verify_application_schema
from quizforge.services.import_manager import ImportManager

logger = logging.getLogger(__name__)
package_logger = logging.getLogger("quizforge")


class SPAFiles(StaticFiles):
    def __init__(self, *, reserved_prefixes: frozenset[str] = frozenset({"api", "health"}), **kwargs: object) -> None:
        super().__init__(**kwargs)  # type: ignore[arg-type]
        self._reserved_prefixes = reserved_prefixes

    async def get_response(self, path: str, scope: Scope) -> Response:
        parts = PurePosixPath(path.replace("\\", "/")).parts
        if parts and parts[0] in self._reserved_prefixes:
            raise HTTPException(status_code=404)
        try:
            return await super().get_response(path, scope)
        except HTTPException as error:
            if error.status_code != 404:
                raise
            if PurePosixPath(path).suffix or (parts and parts[0] == "assets"):
                return Response(status_code=404)
            return await super().get_response("index.html", scope)


class _StructuredFormatter(logging.Formatter):
    def format(self, record: logging.LogRecord) -> str:
        fields = json.dumps(getattr(record, "fields", {}), ensure_ascii=False, default=str)
        return f"{super().format(record)} | {fields}"


def _configure_file_logging(settings: Settings) -> RotatingFileHandler:
    settings.logs_dir.mkdir(exist_ok=True)
    handler = RotatingFileHandler(
        settings.log_file, maxBytes=5 * 1024 * 1024, backupCount=5, encoding="utf-8"
    )
    handler.setFormatter(_StructuredFormatter("%(asctime)s | %(levelname)s | %(name)s | %(message)s"))
    handler.setLevel(settings.log_level)
    package_logger.setLevel(settings.log_level)
    package_logger.addHandler(handler)
    return handler


def _error_response(error: QuizForgeError) -> JSONResponse:
    body = ErrorResponse(
        error=ErrorInfo(code=error.code, message=error.message, detail=error.detail)
    )
    return JSONResponse(status_code=error.status_code, content=body.model_dump(mode="json"))


def _exception_fields(error: Exception, code: ErrorCode) -> dict[str, object]:
    # Frame locations preserve the traceback without paths, SQL arguments or request values.
    frames = [
        {"module": frame.f_globals.get("__name__"), "function": frame.f_code.co_name, "line": line}
        for frame, line in walk_tb(error.__traceback__)
    ]
    return {"code": code.value, "exception": type(error).__name__, "stack": frames}


async def _handle_quizforge_error(request: Request, error: QuizForgeError) -> JSONResponse:
    level = logging.ERROR if error.status_code >= 500 else logging.WARNING
    logger.log(level, "接口错误", extra={"fields": _exception_fields(error, error.code)})
    return _error_response(error)


async def _handle_validation_error(request: Request, error: RequestValidationError) -> JSONResponse:
    details = [
        {"loc": entry["loc"], "type": entry["type"]}
        for entry in error.errors()
    ]
    logger.warning(
        "请求校验失败", extra={"fields": _exception_fields(error, ErrorCode.INVALID_INPUT)}
    )
    return _error_response(QuizForgeError(ErrorCode.INVALID_INPUT, "请求参数无效", details))


async def _handle_unexpected_error(request: Request, error: Exception) -> JSONResponse:
    logger.error(
        "接口发生意外错误", extra={"fields": _exception_fields(error, ErrorCode.INTERNAL_ERROR)}
    )
    return _error_response(QuizForgeError(ErrorCode.INTERNAL_ERROR, "服务器内部错误"))


async def _handle_http_error(request: Request, error: HTTPException) -> JSONResponse:
    if error.status_code >= 500:
        return await _handle_unexpected_error(request, error)
    logger.warning("HTTP 请求无效", extra={"fields": _exception_fields(error, ErrorCode.INVALID_INPUT)})
    return _error_response(QuizForgeError(ErrorCode.INVALID_INPUT, "请求无效"))


def create_app(settings: Settings | None = None, db_engine: Engine | None = None) -> FastAPI:
    if db_engine is None:
        db_engine = (
            engine
            if settings is None
            else create_database_engine(settings.database_url, busy_timeout_ms=settings.db_busy_timeout_ms)
        )
    active_settings = settings if settings is not None else load_settings()
    active_engine = db_engine

    @asynccontextmanager
    async def lifespan(application: FastAPI) -> AsyncIterator[None]:
        if not active_settings.data_dir.is_dir():
            raise RuntimeError(
                "数据目录不存在。请确认配置后在 backend 目录运行 python -m quizforge.init_db"
            )
        with TemporaryFile(dir=active_settings.data_dir):
            pass
        handler = _configure_file_logging(active_settings)
        try:
            verify_application_schema(active_engine)
            if not active_settings.llm_api_key.get_secret_value().strip():
                logger.warning(
                    "未配置模型密钥", extra={"fields": {"code": ErrorCode.LLM_UPSTREAM_ERROR.value}}
                )
            manager = ImportManager(active_settings, application.state.session_factory)
            application.state.import_manager = manager
            manager.restore()
            try:
                yield
            finally:
                await manager.close()
        finally:
            package_logger.removeHandler(handler)
            handler.close()

    application = FastAPI(
        title="QuizForge",
        version=__version__,
        lifespan=lifespan,
        docs_url=None,
        redoc_url=None,
        openapi_url=None,
        exception_handlers={
            QuizForgeError: _handle_quizforge_error,
            RequestValidationError: _handle_validation_error,
            HTTPException: _handle_http_error,
            Exception: _handle_unexpected_error,
        },
    )
    application.state.settings = active_settings
    application.state.session_factory = (
        SessionLocal if active_engine is engine else create_session_factory(active_engine)
    )

    @application.middleware("http")
    async def auth_middleware(request: Request, call_next: RequestResponseEndpoint) -> Response:
        """Pass requests through in the MVP and provide a hook for future user and admin auth."""
        request.state.user_id = active_settings.default_user_id
        return await call_next(request)

    @application.middleware("http")
    async def catch_unexpected_http_error(
        request: Request, call_next: RequestResponseEndpoint
    ) -> Response:
        # Keep the response inside CORS and avoid forwarding raw exceptions to the server log.
        try:
            return await call_next(request)
        except Exception as error:
            return await _handle_unexpected_error(request, error)

    application.add_middleware(
        CORSMiddleware,
        allow_origins=active_settings.allowed_origins,
        allow_methods=["GET", "POST", "PATCH", "DELETE"],
        allow_headers=["Content-Type", mcp.MCP_SESSION_HEADER],
        expose_headers=[mcp.MCP_SESSION_HEADER],
    )

    @application.get("/health", response_model=HealthResponse)
    def health() -> HealthResponse:
        verify_database(active_engine)
        return HealthResponse(version=__version__)

    application.include_router(banks.router)
    application.include_router(documents.router)
    application.include_router(questions.router)
    application.include_router(assets.router)
    application.include_router(answers.router)
    application.include_router(records.router)
    application.include_router(issues.router)
    application.include_router(tutor.router)
    if active_settings.mcp_enabled:
        application.include_router(mcp.create_mcp_router(active_settings.mcp_endpoint_path))

    frontend_dist = active_settings.frontend_dist_path
    if (frontend_dist / "index.html").is_file():
        mcp_root = active_settings.mcp_endpoint_path.strip("/").split("/", 1)[0]
        reserved = frozenset({"api", "health"} | ({mcp_root} if mcp_root else set()))
        # Serve the SPA after the router has checked every registered route.
        application.router.default = SPAFiles(
            directory=frontend_dist, html=True, reserved_prefixes=reserved
        )

    return application


app = create_app()
