"""Persistent catalog models. Import here to register all Alembic metadata."""

from datetime import datetime, timezone
from uuid import UUID, uuid4

from sqlalchemy import (
    BigInteger,
    CheckConstraint,
    Column,
    DateTime,
    Index,
    MetaData,
    String,
    UniqueConstraint,
)
from sqlalchemy.types import TypeDecorator
from sqlmodel import Field, SQLModel

SQLModel.metadata = MetaData(
    naming_convention={
        "ix": "ix_%(table_name)s_%(column_0_name)s",
        "uq": "uq_%(table_name)s_%(column_0_name)s",
        "ck": "ck_%(table_name)s_%(constraint_name)s",
        "fk": "fk_%(table_name)s_%(column_0_name)s_%(referred_table_name)s",
        "pk": "pk_%(table_name)s",
    }
)


class UTCDateTime(TypeDecorator):
    """Round-trip aware UTC timestamps even through SQLite's naive datetime storage."""

    impl = DateTime
    cache_ok = True

    def process_bind_param(self, value, dialect):
        if value is None:
            return None
        if value.tzinfo is None or value.utcoffset() is None:
            raise ValueError("Timestamp must be timezone-aware")
        value = value.astimezone(timezone.utc)
        return value.replace(tzinfo=None) if dialect.name == "sqlite" else value

    def load_dialect_impl(self, dialect):
        return dialect.type_descriptor(DateTime(timezone=True))

    def process_result_value(self, value, dialect):
        if value is None:
            return None
        return (
            value.replace(tzinfo=timezone.utc)
            if value.tzinfo is None
            else value.astimezone(timezone.utc)
        )


def now_utc() -> datetime:
    return datetime.now(timezone.utc)


def timestamp_field():
    return Field(default_factory=now_utc, sa_column=Column(UTCDateTime(), nullable=False))


class Author(SQLModel, table=True):
    __tablename__ = "author"
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    discord_username: str = Field(min_length=1, max_length=100)
    discord_user_id: str | None = Field(default=None, max_length=32, unique=True)


class Media(SQLModel, table=True):
    __tablename__ = "media"
    __table_args__ = (
        CheckConstraint("length(sha256) = 64", name="sha256_length"),
        CheckConstraint("file_size_bytes > 0", name="positive_size"),
        CheckConstraint("width > 0 AND height > 0", name="positive_dimensions"),
        CheckConstraint("frame_count > 0", name="positive_frame_count"),
        CheckConstraint("duration_ms IS NULL OR duration_ms > 0", name="positive_duration"),
        CheckConstraint("average_fps IS NULL OR average_fps > 0", name="positive_fps"),
        CheckConstraint(
            "min_frame_duration_ms IS NULL OR min_frame_duration_ms >= 0", name="min_frame_duration"
        ),
        CheckConstraint(
            "max_frame_duration_ms IS NULL OR max_frame_duration_ms >= 0", name="max_frame_duration"
        ),
        CheckConstraint(
            "min_frame_duration_ms IS NULL OR max_frame_duration_ms IS NULL OR min_frame_duration_ms <= max_frame_duration_ms",
            name="frame_duration_order",
        ),
        CheckConstraint("loop_mode IN ('once', 'finite', 'infinite', 'unknown')", name="loop_mode"),
        CheckConstraint("loop_count_raw IS NULL OR loop_count_raw >= 0", name="loop_count"),
        CheckConstraint("metadata_schema_version > 0", name="metadata_version"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    sha256: str = Field(max_length=64, unique=True)
    original_filename: str | None = Field(default=None, max_length=255)
    format: str = Field(max_length=32)
    mime_type: str = Field(max_length=100)
    file_size_bytes: int = Field(sa_column=Column(BigInteger(), nullable=False))
    width: int
    height: int
    is_animated: bool
    frame_count: int
    duration_ms: int | None = None
    average_fps: float | None = None
    has_variable_frame_timing: bool | None = None
    min_frame_duration_ms: int | None = None
    max_frame_duration_ms: int | None = None
    loop_mode: str = Field(default="unknown", max_length=16)
    loop_count_raw: int | None = None
    has_transparency: bool | None = None
    extractor_name: str = Field(max_length=100)
    extractor_version: str = Field(max_length=100)
    metadata_schema_version: int = 1
    extracted_at: datetime = timestamp_field()
    author_id: UUID | None = Field(
        default=None, foreign_key="author.id", index=True, ondelete="RESTRICT"
    )
    title: str | None = Field(default=None, max_length=255)
    description: str | None = None
    source_url: str | None = Field(default=None, max_length=4096)
    created_at: datetime = Field(
        default_factory=now_utc, sa_column=Column(UTCDateTime(), nullable=False, index=True)
    )
    updated_at: datetime = timestamp_field()
    deleted_at: datetime | None = Field(
        default=None, sa_column=Column(UTCDateTime(), nullable=True)
    )


class MediaFile(SQLModel, table=True):
    __tablename__ = "media_file"
    __table_args__ = (
        UniqueConstraint("media_id", "role"),
        UniqueConstraint("storage_backend", "storage_key"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    media_id: UUID = Field(foreign_key="media.id", ondelete="CASCADE", index=True)
    role: str = Field(default="original", max_length=32)
    storage_backend: str = Field(default="local", max_length=32)
    storage_key: str = Field(sa_column=Column(String(1024), nullable=False))
    created_at: datetime = timestamp_field()


class Tag(SQLModel, table=True):
    __tablename__ = "tag"
    __table_args__ = (CheckConstraint("length(normalized_name) > 0", name="nonempty_name"),)
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(min_length=1, max_length=64)
    normalized_name: str = Field(min_length=1, max_length=64, unique=True)


class MediaTag(SQLModel, table=True):
    __tablename__ = "media_tag"
    __table_args__ = (Index("ix_media_tag_tag_id_media_id", "tag_id", "media_id"),)
    media_id: UUID = Field(primary_key=True, foreign_key="media.id", ondelete="CASCADE")
    tag_id: UUID = Field(primary_key=True, foreign_key="tag.id", ondelete="RESTRICT")
