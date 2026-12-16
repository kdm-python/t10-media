"""Catalog requests, query parameters, and public representations."""

from datetime import datetime
from typing import Annotated, Literal, Self
from uuid import UUID

from pydantic import (
    AwareDatetime,
    BaseModel,
    ConfigDict,
    Field,
    StringConstraints,
    field_validator,
    model_validator,
)

from gif_finder.schemas.imports import EditableMetadata, Filename, TagName, TagSet

Search = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=255)]
Username = Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=100)]
DiscordID = Annotated[str, StringConstraints(pattern=r"^[0-9]{1,32}$")]
PositiveInt = Annotated[int, Field(gt=0, le=2**63 - 1)]
PositiveFloat = Annotated[float, Field(gt=0, allow_inf_nan=False)]


class Pagination(BaseModel):
    model_config = ConfigDict(extra="forbid")

    limit: int = Field(default=50, ge=1, le=100)
    offset: int = Field(default=0, ge=0, le=2**63 - 1)


class Page[T](BaseModel):
    items: list[T]
    total: int
    limit: int
    offset: int


class LookupQuery(Pagination):
    q: Search | None = None


class MediaQuery(LookupQuery):
    filename: Search | None = None
    tag: list[TagName] = Field(default_factory=list, max_length=20)
    tag_mode: Literal["all", "any"] = "all"
    state: Literal["active", "trashed", "all"] = "active"
    author_id: UUID | None = None
    format: Literal["gif", "webp"] | None = None
    is_animated: bool | None = None
    has_transparency: bool | None = None
    min_width: PositiveInt | None = None
    max_width: PositiveInt | None = None
    min_height: PositiveInt | None = None
    max_height: PositiveInt | None = None
    min_duration_ms: PositiveInt | None = None
    max_duration_ms: PositiveInt | None = None
    min_average_fps: PositiveFloat | None = None
    max_average_fps: PositiveFloat | None = None
    min_file_size_bytes: PositiveInt | None = None
    max_file_size_bytes: PositiveInt | None = None
    created_from: AwareDatetime | None = None
    created_to: AwareDatetime | None = None
    sort: Literal[
        "created_at",
        "updated_at",
        "original_filename",
        "filename",
        "title",
        "format",
        "width",
        "height",
        "resolution",
        "duration_ms",
        "average_fps",
        "file_size_bytes",
        "frame_count",
    ] = "created_at"
    direction: Literal["asc", "desc"] = "desc"

    @model_validator(mode="after")
    def validate_ranges(self) -> Self:
        for low, high in (
            ("min_width", "max_width"),
            ("min_height", "max_height"),
            ("min_duration_ms", "max_duration_ms"),
            ("min_average_fps", "max_average_fps"),
            ("min_file_size_bytes", "max_file_size_bytes"),
            ("created_from", "created_to"),
        ):
            start, end = getattr(self, low), getattr(self, high)
            if start is not None and end is not None and start > end:
                raise ValueError(f"{low} must be less than or equal to {high}")
        return self


class MediaUpdate(EditableMetadata):
    tags: TagSet | None = None
    filename: Filename | None = None

    @field_validator("tags")
    @classmethod
    def reject_null_tags(cls, value):
        if value is None:
            raise ValueError("Supply one to five distinct tags")
        return value


class TagWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    name: TagName


class TagRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    name: str
    normalized_name: str


class AuthorWrite(BaseModel):
    model_config = ConfigDict(extra="forbid")
    discord_username: Username
    discord_user_id: DiscordID | None = None


class AuthorUpdate(AuthorWrite):
    discord_username: Username | None = None

    @field_validator("discord_username")
    @classmethod
    def reject_null_username(cls, value):
        if value is None:
            raise ValueError("A Discord username is required")
        return value


class AuthorRecord(BaseModel):
    model_config = ConfigDict(from_attributes=True)
    id: UUID
    discord_username: str
    discord_user_id: str | None


class ImportResult(BaseModel):
    media_id: UUID
    original_filename: str | None
    filename: str | None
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


class MediaRecord(ImportResult):
    author: AuthorRecord | None
    content_url: str | None
    extractor_name: str
    extractor_version: str
    metadata_schema_version: int
    extracted_at: datetime
    updated_at: datetime
    deleted_at: datetime | None
