from collections.abc import AsyncIterator
from contextlib import asynccontextmanager
import logging

from asyncpg import DataError
from fastapi import FastAPI, Request
from fastapi.exceptions import RequestValidationError
from fastapi.middleware.cors import CORSMiddleware
from fastapi.responses import JSONResponse
from sqlalchemy.exc import DBAPIError, SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app.api.router import api_router
from app.core.config import get_settings
from app.core.errors import AppError
from app.db.session import engine
from app.services.assistant import recover_orphaned_streams
from app.services.llm import get_llm_provider

logger = logging.getLogger(__name__)


def show_app_logs() -> None:
    """Print the app's INFO logs, such as one line per model request (OBS-1).

    Uvicorn sets up only its own logs, so without this they are dropped."""
    app_logger = logging.getLogger("app")
    app_logger.setLevel(logging.INFO)
    if not app_logger.handlers:
        handler = logging.StreamHandler()
        handler.setFormatter(logging.Formatter("%(levelname)s:     %(name)s %(message)s"))
        app_logger.addHandler(handler)


show_app_logs()

_HTTP_STATUS_CODES = {
    401: "unauthorized",
    403: "forbidden",
    404: "not_found",
    405: "method_not_allowed",
    409: "conflict",
    422: "validation_error",
}


def register_exception_handlers(app: FastAPI) -> None:
    @app.exception_handler(AppError)
    async def handle_app_error(_: Request, exc: AppError) -> JSONResponse:
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": exc.code, "message": exc.message},
        )

    @app.exception_handler(RequestValidationError)
    async def handle_validation_error(_: Request, exc: RequestValidationError) -> JSONResponse:
        details = [
            {
                "field": ".".join(str(part) for part in err["loc"]),
                "message": err["msg"],
            }
            for err in exc.errors()
        ]
        return JSONResponse(
            status_code=422,
            content={
                "code": "validation_error",
                "message": "Invalid request",
                "details": details,
            },
        )

    @app.exception_handler(DBAPIError)
    async def handle_database_error(_: Request, exc: DBAPIError) -> JSONResponse:
        if not (getattr(exc.orig, "sqlstate", None) or "").startswith("22") and not isinstance(
            exc.orig.__cause__, DataError
        ):
            raise exc
        return JSONResponse(
            status_code=422,
            content={"code": "validation_error", "message": "Invalid request"},
        )

    @app.exception_handler(StarletteHTTPException)
    async def handle_http_exception(_: Request, exc: StarletteHTTPException) -> JSONResponse:
        code = _HTTP_STATUS_CODES.get(exc.status_code, "http_error")
        return JSONResponse(
            status_code=exc.status_code,
            content={"code": code, "message": str(exc.detail)},
            headers=exc.headers,
        )


@asynccontextmanager
async def lifespan(_: FastAPI) -> AsyncIterator[None]:
    get_llm_provider()  # Loads the model library now, not during the first message.
    try:
        recovered = await recover_orphaned_streams()
        if recovered:
            logger.info("Recovered %s orphaned assistant stream(s) on startup", recovered)
    except (SQLAlchemyError, OSError) as exc:
        logger.warning("Skipped startup orphaned stream recovery: %s", exc)
    yield
    await engine.dispose()


app = FastAPI(title="Telltale API", version="0.1.0", lifespan=lifespan)
settings = get_settings()
app.add_middleware(
    CORSMiddleware,
    allow_origins=settings.cors_origin_list,
    allow_credentials=False,
    allow_methods=["GET", "POST", "PUT", "PATCH", "DELETE", "OPTIONS"],
    allow_headers=["Authorization", "Content-Type"],
)
register_exception_handlers(app)
app.include_router(api_router)
