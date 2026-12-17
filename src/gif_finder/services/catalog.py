"""Read and update the catalog while preserving the original media snapshot."""

from collections import defaultdict
from uuid import UUID

from sqlalchemy import BigInteger, cast, delete, func, or_, update
from sqlmodel import Session, select

from gif_finder.models import Author, Media, MediaFile, MediaTag, Tag
from gif_finder.models.types import now_utc
from gif_finder.schemas.catalog import MediaQuery, MediaRecord, MediaUpdate, Page, Pagination
from gif_finder.schemas.imports import normalize_tag
from gif_finder.services.tags import resolve_tags
from gif_finder.storage.local import LocalStorage, StorageError


class MediaNotFound(LookupError):
    """The requested item is unavailable in the selected catalog state."""


class UnknownAuthor(ValueError):
    """The requested author ID is absent from the catalog."""


def paginate(session: Session, query, filters: Pagination):
    total = session.exec(select(func.count()).select_from(query.order_by(None).subquery())).one()
    rows = session.exec(query.offset(filters.offset).limit(filters.limit)).all()
    return rows, total


def media_records(session: Session, media: list[Media]) -> list[MediaRecord]:
    if not media:
        return []
    tags = defaultdict(list)
    for media_id, name in session.exec(
        select(MediaTag.media_id, Tag.name)
        .join(Tag, Tag.id == MediaTag.tag_id)
        .where(MediaTag.media_id.in_(item.id for item in media))
        .order_by(Tag.normalized_name)
    ):
        tags[media_id].append(name)
    author_ids = {item.author_id for item in media if item.author_id is not None}
    authors = (
        {
            author.id: author
            for author in session.exec(select(Author).where(Author.id.in_(author_ids)))
        }
        if author_ids
        else {}
    )
    return [
        MediaRecord.model_validate(
            {
                **item.model_dump(),
                "media_id": item.id,
                "tags": tags[item.id],
                "author": authors.get(item.author_id),
                "content_url": f"/api/v1/media/{item.id}/content"
                if item.deleted_at is None
                else None,
            }
        )
        for item in media
    ]


def get_media(session: Session, media_id: UUID, *, include_trashed: bool = False) -> Media:
    media = session.get(Media, media_id)
    if media is None or (media.deleted_at is not None and not include_trashed):
        raise MediaNotFound("Media not found")
    return media


def original_key(session: Session, media: Media, storage: LocalStorage) -> str:
    original = session.exec(
        select(MediaFile).where(MediaFile.media_id == media.id, MediaFile.role == "original")
    ).one_or_none()
    key = storage.original_key(media.sha256, media.format)
    if original is None or original.storage_backend != storage.backend:
        raise StorageError("Original file not available")
    if original.storage_key != key:
        raise StorageError("Storage key does not match the original")
    return key


def filename_matches(term: str):
    return or_(
        Media.filename.icontains(term, autoescape=True),
        Media.original_filename.icontains(term, autoescape=True),
    )


def list_media(session: Session, filters: MediaQuery) -> Page[MediaRecord]:
    query = select(Media)
    if filters.state == "active":
        query = query.where(Media.deleted_at.is_(None))
    if filters.state == "trashed":
        query = query.where(Media.deleted_at.is_not(None))

    if filters.q:
        tagged = (
            select(MediaTag.media_id)
            .join(Tag, Tag.id == MediaTag.tag_id)
            .where(Tag.normalized_name.contains(normalize_tag(filters.q), autoescape=True))
        )
        matching_authors = select(Author.id).where(
            Author.discord_username.icontains(filters.q, autoescape=True)
        )
        query = query.where(
            or_(
                Media.title.icontains(filters.q, autoescape=True),
                Media.description.icontains(filters.q, autoescape=True),
                filename_matches(filters.q),
                Media.id.in_(tagged),
                Media.author_id.in_(matching_authors),
            )
        )

    if filters.filename:
        query = query.where(filename_matches(filters.filename))

    if filters.tag:
        names = {normalize_tag(name) for name in filters.tag}
        matching = (
            select(MediaTag.media_id)
            .join(Tag, Tag.id == MediaTag.tag_id)
            .where(Tag.normalized_name.in_(names))
        )
        if filters.tag_mode == "all":
            matching = matching.group_by(MediaTag.media_id).having(func.count() == len(names))
        query = query.where(Media.id.in_(matching))

    for name in ("author_id", "format", "is_animated", "has_transparency"):
        value = getattr(filters, name)
        if value is not None:
            query = query.where(getattr(Media, name) == value)
    for name in ("width", "height", "duration_ms", "average_fps", "file_size_bytes"):
        column = getattr(Media, name)
        low, high = getattr(filters, f"min_{name}"), getattr(filters, f"max_{name}")
        if low is not None:
            query = query.where(column >= low)
        if high is not None:
            query = query.where(column <= high)
    if filters.created_from is not None:
        query = query.where(Media.created_at >= filters.created_from)
    if filters.created_to is not None:
        query = query.where(Media.created_at <= filters.created_to)

    sort_column = (
        cast(Media.width, BigInteger) * Media.height
        if filters.sort == "resolution"
        else getattr(Media, filters.sort)
    )
    order = sort_column.asc() if filters.direction == "asc" else sort_column.desc()
    rows, total = paginate(session, query.order_by(order.nulls_last(), Media.id), filters)
    return Page[MediaRecord](
        items=media_records(session, rows), total=total, limit=filters.limit, offset=filters.offset
    )


def edit_media(session: Session, media_id: UUID, changes: MediaUpdate) -> MediaRecord:
    values = changes.model_dump(mode="json", exclude_unset=True, exclude={"tags", "author_id"})
    if "author_id" in changes.model_fields_set:
        values["author_id"] = changes.author_id
    with session.begin():
        if not values and changes.tags is None:
            return media_records(session, [get_media(session, media_id)])[0]

        # Begin with a write to serialize tag replacement and lifecycle changes.
        active = session.execute(
            update(Media)
            .where(Media.id == media_id, Media.deleted_at.is_(None))
            .values(updated_at=now_utc())
            .returning(Media.id)
        ).scalar_one_or_none()
        if active is None:
            raise MediaNotFound("Media not found")
        if changes.author_id is not None and session.get(Author, changes.author_id) is None:
            raise UnknownAuthor("Author does not exist")

        media = get_media(session, media_id)
        if "filename" in values and values["filename"] is None:
            values["filename"] = media.original_filename
        media.sqlmodel_update(values)
        if changes.tags is not None:
            tags = resolve_tags(session, changes.tags)
            session.execute(delete(MediaTag).where(MediaTag.media_id == media_id))
            session.add_all(MediaTag(media_id=media_id, tag_id=tag.id) for tag in tags)
        session.flush()
        return media_records(session, [media])[0]


def change_trash_state(session: Session, media_id: UUID, *, trashed: bool) -> MediaRecord:
    now = now_utc()
    with session.begin():
        previous_state = Media.deleted_at.is_(None) if trashed else Media.deleted_at.is_not(None)
        session.execute(
            update(Media)
            .where(Media.id == media_id, previous_state)
            .values(deleted_at=now if trashed else None, updated_at=now)
        )
        return media_records(session, [get_media(session, media_id, include_trashed=True)])[0]
