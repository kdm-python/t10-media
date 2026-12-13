"""Import a byte stream into storage and publish its catalog record."""

from dataclasses import asdict, dataclass
from typing import BinaryIO
from uuid import UUID

from sqlalchemy import Engine
from sqlalchemy.exc import IntegrityError
from sqlmodel import Session, select

from gif_finder.config import Settings
from gif_finder.logging import get_logger
from gif_finder.media.inspection import InspectionLimits, MediaInputError, inspect_media
from gif_finder.models import Author, Media, MediaFile, MediaTag, Tag
from gif_finder.schemas.imports import ImportMetadata, normalize_tag
from gif_finder.storage.local import LocalStorage

log = get_logger(__name__)


class DuplicateMediaError(ValueError):
    def __init__(self, media_id: UUID):
        self.media_id = media_id
        super().__init__(f"An identical original already exists: {media_id}")


@dataclass(frozen=True)
class ImportedMedia:
    media_id: UUID
    storage_key: str
    media: Media
    tags: tuple[str, ...]


def _original_filename(value: str | None) -> str | None:
    if value is None:
        return None
    basename = value.replace("\\", "/").rsplit("/", 1)[-1]
    if (
        basename in {"", ".", ".."}
        or len(basename) > 255
        or any(not character.isprintable() for character in basename)
    ):
        raise MediaInputError("Invalid original filename")
    return basename


class MediaIngestor:
    def __init__(self, engine: Engine, settings: Settings):
        self.engine = engine
        self.storage = LocalStorage(settings.media_root)
        self.limits = InspectionLimits.from_settings(settings)

    def _reject_duplicate(self, digest: str) -> None:
        with Session(self.engine) as session:
            existing = session.exec(select(Media.id).where(Media.sha256 == digest)).first()
        if existing is not None:
            raise DuplicateMediaError(existing)

    def ingest(
        self, source: BinaryIO, metadata: ImportMetadata, *, original_filename: str | None = None
    ) -> ImportedMedia:
        filename = _original_filename(original_filename)
        if metadata.author_id is not None:
            with Session(self.engine) as session:
                if session.get(Author, metadata.author_id) is None:
                    raise MediaInputError("Author does not exist")

        with self.storage.stage(source, self.limits.max_bytes) as staged:
            self._reject_duplicate(staged.fingerprint.sha256)
            result = inspect_media(staged.file, self.limits)
            key = self.storage.commit_original(staged, result.format)
            media = Media(
                **result.model_dump(
                    exclude={"aspect_ratio", "orientation", "frame_durations_ms", "warnings"}
                ),
                **asdict(staged.fingerprint),
                original_filename=filename,
                author_id=metadata.author_id,
                title=metadata.title,
                description=metadata.description,
                source_url=str(metadata.source_url) if metadata.source_url else None,
            )

            try:
                with Session(self.engine, expire_on_commit=False) as session, session.begin():
                    session.add(media)
                    # Start with a write so SQLite serializes writers before tag lookup.
                    session.flush()
                    media_id = media.id
                    labels = {normalize_tag(label): label for label in metadata.tags}
                    tags = {
                        tag.normalized_name: tag
                        for tag in session.exec(select(Tag).where(Tag.normalized_name.in_(labels)))
                    }
                    for normalized, label in labels.items():
                        tag = tags.get(normalized)
                        if tag is None:
                            tag = Tag(name=label, normalized_name=normalized)
                            tags[normalized] = tag
                            session.add(tag)
                    session.flush()
                    session.add_all(
                        MediaTag(media_id=media_id, tag_id=tag.id) for tag in tags.values()
                    )
                    session.add(
                        MediaFile(
                            media_id=media_id, storage_key=key, storage_backend=self.storage.backend
                        )
                    )
            except IntegrityError:
                # Two imports can pass the early hash lookup. The database is authoritative.
                self._reject_duplicate(staged.fingerprint.sha256)
                raise

        log.info(
            "Imported media | id={} format={} frames={}",
            media_id,
            result.format,
            result.frame_count,
        )
        for warning in result.warnings:
            log.warning("Inspection warning | id={} | {}", media_id, warning)
        return ImportedMedia(media_id, key, media, tuple(tags[name].name for name in labels))
