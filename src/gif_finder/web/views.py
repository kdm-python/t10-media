"""HTML routes for the local media library."""

from io import BytesIO
from os import fstat
from pathlib import Path
from urllib.parse import urlencode
from uuid import UUID

from fastapi import APIRouter, HTTPException, Request, Response
from fastapi.responses import FileResponse, HTMLResponse
from fastapi.templating import Jinja2Templates
from jinja2 import Environment, FileSystemLoader, select_autoescape
from markdown_it import MarkdownIt
from PIL import Image
from pydantic import ValidationError
from sqlmodel import Session, select

from gif_finder.api.catalog import SUPPORTED_TYPES, CatalogSession
from gif_finder.logging import get_logger
from gif_finder.models import Author, Tag
from gif_finder.schemas.catalog import MediaQuery
from gif_finder.services.catalog import (
    MediaNotFound,
    get_media,
    list_media,
    media_records,
    original_key,
)
from gif_finder.storage.local import LocalStorage, StorageError

ROOT = Path(__file__).parent
APP_TITLE = "T10 Media Finder"
ASSETS = {
    "css/site.css": "text/css",
    "js/site.js": "text/javascript",
    "images/grey_rat.avif": "image/avif",
    "images/yt_smile.jpg": "image/jpeg",
    "images/streamer_games_win.jpeg": "image/jpeg",
}
PAGE_SIZE = 24
SORT_OPTIONS = {
    "created_at": "Date added",
    "updated_at": "Last edited",
    "filename": "Catalog filename",
    "original_filename": "Original filename",
    "title": "Title",
    "resolution": "Resolution",
    "duration_ms": "Duration",
    "average_fps": "Frame rate",
    "frame_count": "Frame count",
    "file_size_bytes": "File size",
}
FILTER_FIELDS = {
    "q",
    "filename",
    "tag_mode",
    "author_id",
    "format",
    "is_animated",
    "has_transparency",
    "min_width",
    "min_height",
    "min_duration_ms",
    "min_average_fps",
    "sort",
    "direction",
    "offset",
}

env = Environment(
    loader=FileSystemLoader(ROOT / "templates"), autoescape=select_autoescape(("html",))
)
env.globals["app_title"] = APP_TITLE
templates = Jinja2Templates(env=env)
markdown = MarkdownIt("commonmark", {"html": False})
router = APIRouter(include_in_schema=False)
log = get_logger(__name__)


def _options(session: Session) -> dict:
    return {
        "authors": session.exec(select(Author).order_by(Author.discord_username, Author.id)).all(),
        "tags": session.exec(select(Tag.name).order_by(Tag.normalized_name)).all(),
    }


def _render(request: Request, template: str, **context) -> HTMLResponse:
    return templates.TemplateResponse(request=request, name=template, context=context)


@router.get("/static/{asset_path:path}", name="site_asset")
def site_asset(asset_path: str) -> FileResponse:
    mime = ASSETS.get(asset_path)
    if mime is None:
        raise HTTPException(404, "Asset not found")
    return FileResponse(
        ROOT / "static" / asset_path,
        media_type=mime,
        headers={"X-Content-Type-Options": "nosniff"},
    )


@router.get("/", response_class=HTMLResponse)
def home(request: Request) -> HTMLResponse:
    tokens = markdown.parse((ROOT / "content" / "intro.md").read_text(encoding="utf-8"))
    title_html = APP_TITLE
    if tokens and tokens[0].type == "heading_open" and tokens[0].tag == "h1":
        title_html = markdown.renderer.renderInline(tokens[1].children, markdown.options, {})
        tokens = tokens[3:]
    intro_html = markdown.renderer.render(tokens, markdown.options, {})
    return _render(
        request, "home.html", active="home", title_html=title_html, intro_html=intro_html
    )


@router.get("/browse", name="browse", response_class=HTMLResponse)
@router.get("/trash", name="trash", response_class=HTMLResponse)
def browse(request: Request, session: CatalogSession) -> HTMLResponse:
    trashed = request.url.path.endswith("/trash")
    section = "trash" if trashed else "browse"
    query = request.query_params
    values = {key: query[key].strip() for key in FILTER_FIELDS if query.get(key, "").strip()}
    tag_values = [tag.strip() for tag in query.getlist("tag") if tag.strip()]
    values["tag"] = tag_values
    error = None
    try:
        filters = MediaQuery(**values, limit=PAGE_SIZE, state="trashed" if trashed else "active")
    except ValidationError:
        error = "Check the filters and try again. Tags must contain 1–64 characters."
        page = None
    else:
        page = list_media(session, filters)
        if page.offset and page.offset >= page.total:
            filters.offset = max(0, (page.total - 1) // PAGE_SIZE * PAGE_SIZE)
            page = list_media(session, filters)

    base_url = request.url_for(section).replace(
        query=urlencode(
            {key: value for key, value in values.items() if key != "offset"}, doseq=True
        )
    )
    return _render(
        request,
        "browse.html",
        active=section,
        page=page,
        error=error,
        values=values,
        previous=base_url.include_query_params(offset=max(0, page.offset - PAGE_SIZE))
        if page and page.offset
        else None,
        next_page=base_url.include_query_params(offset=page.offset + PAGE_SIZE)
        if page and page.offset + PAGE_SIZE < page.total
        else None,
        sort_options=SORT_OPTIONS,
        **_options(session),
    )


@router.get("/add", response_class=HTMLResponse)
def add_media(request: Request, session: CatalogSession) -> HTMLResponse:
    return _render(request, "add.html", active="add", **_options(session))


@router.get("/media/{media_id}", response_class=HTMLResponse)
def media_page(request: Request, media_id: UUID, session: CatalogSession) -> HTMLResponse:
    try:
        media = get_media(session, media_id, include_trashed=True)
    except MediaNotFound:
        return templates.TemplateResponse(request=request, name="missing.html", status_code=404)
    record = media_records(session, [media])[0]
    return _render(
        request,
        "detail.html",
        active="trash" if record.deleted_at else "browse",
        media=record,
        **_options(session),
    )


@router.get("/media/{media_id}/thumbnail", name="thumbnail")
def thumbnail(request: Request, media_id: UUID, session: CatalogSession) -> Response:
    media = get_media(session, media_id)
    storage = LocalStorage(request.app.state.settings.media_root)
    try:
        key = original_key(session, media, storage)
        with storage.open_original(key) as source:
            if fstat(source.fileno()).st_size != media.file_size_bytes:
                raise StorageError("Stored original size does not match the catalog")
            try:
                data = storage.read_thumbnail(media.sha256)
            except FileNotFoundError:
                with Image.open(source, formats=[media.format.upper()]) as image:
                    if image.size != (media.width, media.height):
                        raise StorageError("Stored original dimensions do not match the catalog")
                    # Convert the first frame before resizing for correct GIF transparency.
                    with image.convert("RGBA") as frame, BytesIO() as output:
                        frame.thumbnail((480, 360), Image.Resampling.LANCZOS)
                        frame.save(output, "WEBP", quality=82)
                        data = output.getvalue()
                try:
                    storage.store_thumbnail(media.sha256, data)
                except (OSError, StorageError):
                    log.warning("Thumbnail cache write failed | id={}", media_id)
    except (OSError, StorageError, ValueError, Image.DecompressionBombError):
        log.warning("Thumbnail unavailable | id={}", media_id)
        raise HTTPException(404, "Thumbnail not available") from None
    return Response(
        data,
        media_type=SUPPORTED_TYPES["webp"],
        headers={"Cache-Control": "private, no-cache", "X-Content-Type-Options": "nosniff"},
    )
