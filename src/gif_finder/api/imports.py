"""HTTP entry points for uploading or downloading GIF and WebP originals."""

from collections.abc import Awaitable, Callable
from datetime import datetime
from tempfile import TemporaryFile
from typing import Annotated, BinaryIO
from uuid import UUID

import anyio
from fastapi import APIRouter, File, Form, HTTPException, Request, Response, UploadFile
from fastapi.concurrency import run_in_threadpool
from fastapi.exceptions import RequestValidationError
from fastapi.routing import APIRoute
from pydantic import BaseModel, Field, ValidationError

from gif_finder.config import Settings
from gif_finder.media.inspection import MediaInputError, MediaTooLargeError, UnsupportedMediaError
from gif_finder.schemas.imports import ImportMetadata
from gif_finder.services.download import DownloadError, DownloadTimeoutError, download_original
from gif_finder.services.ingestion import DuplicateMediaError, MediaIngestor


class URLImport(ImportMetadata):
    url: str = Field(min_length=1, max_length=8192, description="Direct HTTPS download URL")


class ImportResult(BaseModel):
    media_id: UUID
    original_filename: str | None
    tags: tuple[str, ...]
    author_id: UUID | None
    title: str | None
    description: str | None
    source_url: str | None
    sha256: str
    file_size_bytes: int
    format: str
    mime_type: str
    width: int
    height: int
    is_animated: bool
    frame_count: int
    duration_ms: int | None
    average_fps: float | None
    has_variable_frame_timing: bool | None
    min_frame_duration_ms: int | None
    max_frame_duration_ms: int | None
    loop_mode: str
    loop_count_raw: int | None
    has_transparency: bool | None
    created_at: datetime


class ImportRoute(APIRoute):
    """Limit simultaneous work before FastAPI begins reading the request body."""

    def get_route_handler(self) -> Callable[[Request], Awaitable[Response]]:
        handle = super().get_route_handler()

        async def limited(request: Request) -> Response:
            slots = request.app.state.import_slots
            try:
                slots.acquire_nowait()
            except anyio.WouldBlock:
                raise HTTPException(
                    503,
                    "All import slots are busy; try again shortly",
                    headers={"Retry-After": "1"},
                ) from None

            deadline = (
                anyio.current_time() + request.app.state.settings.import_upload_timeout_seconds
            )

            async def receive():
                try:
                    with anyio.fail_after(max(0, deadline - anyio.current_time())):
                        return await request.receive()
                except TimeoutError:
                    raise HTTPException(408, "Timed out reading the import request") from None

            try:
                return await handle(Request(request.scope, receive))
            except RequestValidationError as exc:
                # Keep signed URLs and other input values out of validation responses.
                raise HTTPException(422, _validation_details(exc.errors())) from None
            finally:
                slots.release()

        return limited


def _validation_details(errors: list) -> list[dict]:
    return [{key: error[key] for key in ("loc", "msg", "type")} for error in errors]


async def _import(
    request: Request, source: BinaryIO, metadata: ImportMetadata, filename: str | None
) -> ImportResult:
    ingestor = MediaIngestor(request.app.state.engine, request.app.state.settings)
    try:
        imported = await run_in_threadpool(
            ingestor.ingest, source, metadata, original_filename=filename
        )
    except DuplicateMediaError as exc:
        raise HTTPException(
            409, {"message": "An identical original already exists", "media_id": str(exc.media_id)}
        ) from None
    except MediaTooLargeError as exc:
        raise HTTPException(413, str(exc)) from None
    except UnsupportedMediaError as exc:
        raise HTTPException(415, str(exc)) from None
    except MediaInputError as exc:
        raise HTTPException(422, str(exc)) from None

    return ImportResult.model_validate(
        {"media_id": imported.media_id, "tags": imported.tags, **imported.media.model_dump()}
    )


def create_import_router(settings: Settings) -> APIRouter:
    router = APIRouter(prefix="/api/v1/media", tags=["Import"], route_class=ImportRoute)

    @router.post(
        "",
        status_code=201,
        max_body_size=settings.media_max_bytes + 64 * 1024,
        form_limits={"max_files": 1, "max_fields": 24, "max_part_size": 48 * 1024},
        responses={
            408: {"description": "Upload timed out"},
            409: {"description": "Exact duplicate; includes the existing media ID"},
            413: {"description": "Upload exceeded the configured size limit"},
            415: {"description": "Unsupported media format"},
            503: {"description": "All import slots are busy"},
        },
    )
    async def upload(
        request: Request,
        file: Annotated[UploadFile, File()],
        tags: Annotated[list[str], Form()],
        author_id: Annotated[UUID | None, Form()] = None,
        title: Annotated[str | None, Form()] = None,
        description: Annotated[str | None, Form()] = None,
        source_url: Annotated[str | None, Form()] = None,
    ) -> ImportResult:
        try:
            metadata = ImportMetadata(
                tags=tags,
                author_id=author_id,
                title=title,
                description=description,
                source_url=source_url,
            )
        except ValidationError as exc:
            raise HTTPException(422, _validation_details(exc.errors())) from None
        if file.size is not None and file.size > settings.media_max_bytes:
            raise HTTPException(
                413, f"Media exceeds the configured {settings.media_max_bytes}-byte limit"
            )
        return await _import(request, file.file, metadata, file.filename)

    @router.post(
        "/import-url",
        status_code=201,
        max_body_size=64 * 1024,
        responses={
            409: {"description": "Exact duplicate; includes the existing media ID"},
            413: {"description": "Download exceeded the configured size limit"},
            415: {"description": "Unsupported media format"},
            502: {"description": "Remote server could not provide the original"},
            503: {"description": "All import slots are busy"},
            504: {"description": "Download timed out"},
        },
    )
    async def import_url(request: Request, payload: URLImport) -> ImportResult:
        with TemporaryFile() as file:
            try:
                filename = await download_original(payload.url, file, settings)
            except MediaTooLargeError as exc:
                raise HTTPException(413, str(exc)) from None
            except MediaInputError as exc:
                raise HTTPException(422, str(exc)) from None
            except DownloadTimeoutError as exc:
                raise HTTPException(504, str(exc)) from None
            except DownloadError as exc:
                raise HTTPException(502, str(exc)) from None
            return await _import(request, file, payload, filename)

    return router
