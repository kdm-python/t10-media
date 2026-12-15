"""Media lookup, metadata editing, original delivery, and trash."""

from typing import Annotated
from uuid import UUID

from fastapi import APIRouter, Depends, HTTPException, Query, Request, Response
from fastapi.responses import FileResponse
from sqlmodel import Session, select

from gif_finder.db import get_session
from gif_finder.logging import get_logger
from gif_finder.models import MediaFile
from gif_finder.schemas.catalog import MediaQuery, MediaRecord, MediaUpdate, Page
from gif_finder.services.catalog import (
    change_trash_state,
    edit_media,
    get_media,
    list_media,
    media_records,
)
from gif_finder.storage.local import LocalStorage, StorageError

router = APIRouter(prefix="/api/v1/media", tags=["Catalog"])
log = get_logger(__name__)
CatalogSession = Annotated[Session, Depends(get_session, scope="function")]
SUPPORTED_TYPES = {"gif": "image/gif", "webp": "image/webp"}


@router.get("")
def search_media(
    filters: Annotated[MediaQuery, Query()], session: CatalogSession
) -> Page[MediaRecord]:
    return list_media(session, filters)


@router.get("/{media_id}")
def media_detail(
    media_id: UUID, session: CatalogSession, include_trashed: bool = False
) -> MediaRecord:
    return media_records(session, [get_media(session, media_id, include_trashed=include_trashed)])[
        0
    ]


@router.patch("/{media_id}", max_body_size=128 * 1024)
def update_media(media_id: UUID, changes: MediaUpdate, session: CatalogSession) -> MediaRecord:
    return edit_media(session, media_id, changes)


@router.delete("/{media_id}", status_code=204)
def trash_media(media_id: UUID, session: CatalogSession) -> Response:
    change_trash_state(session, media_id, trashed=True)
    return Response(status_code=204)


@router.post("/{media_id}/restore")
def restore_media(media_id: UUID, session: CatalogSession) -> MediaRecord:
    return change_trash_state(session, media_id, trashed=False)


def _safe_filename(name: str) -> bool:
    return bool(
        name
        and name not in {".", ".."}
        and "/" not in name
        and "\\" not in name
        and name.isprintable()
        and name.strip()
    )


@router.head("/{media_id}/content", include_in_schema=False)
@router.get(
    "/{media_id}/content",
    response_class=FileResponse,
    responses={
        200: {
            "content": {
                mime: {"schema": {"type": "string", "format": "binary"}}
                for mime in SUPPORTED_TYPES.values()
            }
        },
        206: {"description": "Requested byte range"},
        404: {"description": "Media or original not available"},
    },
)
def original_content(
    media_id: UUID,
    request: Request,
    session: CatalogSession,
    download: bool = False,
    filename: Annotated[str | None, Query(min_length=1, max_length=255)] = None,
) -> FileResponse:
    media = get_media(session, media_id)
    if filename is not None:
        if not download or not _safe_filename(filename):
            raise HTTPException(422, "Set download=true and provide a valid filename")
    else:
        filename = media.original_filename
        if not filename or not _safe_filename(filename):
            filename = f"{media_id}.{media.format}"

    original = session.exec(
        select(MediaFile).where(MediaFile.media_id == media_id, MediaFile.role == "original")
    ).one_or_none()
    storage = LocalStorage(request.app.state.settings.media_root)
    mime_type = SUPPORTED_TYPES.get(media.format)
    if original is None or original.storage_backend != storage.backend or mime_type is None:
        raise HTTPException(404, "Original file not available")
    try:
        if original.storage_key != storage.original_key(media.sha256, media.format):
            raise StorageError("Storage key does not match the original")
        path, stat_result = storage.describe_original(original.storage_key)
        if stat_result.st_size != media.file_size_bytes:
            raise StorageError("Stored original size does not match the catalog")
    except (OSError, StorageError):
        log.warning("Original unavailable | id={}", media_id)
        raise HTTPException(404, "Original file not available") from None
    return FileResponse(
        path,
        stat_result=stat_result,
        media_type=mime_type,
        filename=filename,
        content_disposition_type="attachment" if download else "inline",
        headers={"Cache-Control": "private, no-store", "X-Content-Type-Options": "nosniff"},
    )
