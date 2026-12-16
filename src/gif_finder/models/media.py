"""Catalog item and extracted media metadata."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import BigInteger, CheckConstraint, Column
from sqlmodel import Field, SQLModel

from .types import UTCDateTime, now_utc, timestamp_field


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
    filename: str | None = Field(default=None, max_length=255)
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
