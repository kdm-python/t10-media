"""Application factory. Database migrations are an explicit deployment step."""

from contextlib import asynccontextmanager
from time import perf_counter
from uuid import uuid4

import anyio
from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse
from sqlalchemy import text

from gif_finder.api.catalog import router as catalog_router
from gif_finder.api.catalog_lookups import authors, tags
from gif_finder.api.imports import create_import_router
from gif_finder.config import Settings, get_settings
from gif_finder.db import create_db_engine
from gif_finder.logging import configure_logging, get_logger
from gif_finder.services.catalog import MediaNotFound, UnknownAuthor
from gif_finder.web.views import APP_TITLE
from gif_finder.web.views import router as web_router


def create_app(settings: Settings | None = None) -> FastAPI:
    settings = settings or get_settings()
    configure_logging(settings.log_level)
    log = get_logger("api")

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        app.state.engine = create_db_engine(settings)
        app.state.import_slots = anyio.Semaphore(settings.import_max_concurrent)
        log.info("Application started | mode={}", settings.mode)
        try:
            yield
        finally:
            app.state.engine.dispose()
            log.info("Application stopped")

    app = FastAPI(title=APP_TITLE, version="0.1.0", lifespan=lifespan)
    app.state.settings = settings
    app.include_router(create_import_router(settings))
    app.include_router(catalog_router)
    app.include_router(tags)
    app.include_router(authors)
    app.include_router(web_router)

    @app.exception_handler(MediaNotFound)
    async def media_not_found(_request: Request, exc: MediaNotFound) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=404)

    @app.exception_handler(UnknownAuthor)
    async def author_not_found(_request: Request, exc: UnknownAuthor) -> JSONResponse:
        return JSONResponse({"detail": str(exc)}, status_code=422)

    @app.middleware("http")
    async def request_logging(request: Request, call_next):
        request_id = uuid4().hex
        start = perf_counter()
        # Do not log URLs/query strings: import URLs may contain credentials.
        with log.contextualize(request_id=request_id):
            try:
                response = await call_next(request)
            except Exception:
                log.exception(
                    "Request failed | request_id={} method={}", request_id, request.method
                )
                raise
            log.info(
                "Request | request_id={} method={} status={} duration_ms={:.1f}",
                request_id,
                request.method,
                response.status_code,
                (perf_counter() - start) * 1000,
            )
        response.headers["X-Request-ID"] = request_id
        return response

    @app.get("/health")
    def health(request: Request) -> dict[str, str]:
        with request.app.state.engine.connect() as connection:
            connection.execute(text("SELECT 1"))
        return {"status": "ok"}

    return app
