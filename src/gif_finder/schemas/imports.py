"""Editable metadata accepted when importing an original."""

from typing import Annotated
from unicodedata import normalize
from uuid import UUID

from pydantic import BaseModel, ConfigDict, Field, HttpUrl, field_validator

TagName = Annotated[str, Field(min_length=1, max_length=64)]


def normalize_tag(value: str) -> str:
    return normalize("NFKC", value).strip().casefold()


class ImportMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    tags: tuple[TagName, ...]
    author_id: UUID | None = None
    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    source_url: HttpUrl | None = None

    @field_validator("tags", mode="before")
    @classmethod
    def clean_tags(cls, values):
        if not isinstance(values, (tuple, list)) or not all(isinstance(v, str) for v in values):
            return values
        labels: dict[str, str] = {}
        for value in values:
            label = normalize("NFKC", value).strip()
            key = normalize_tag(label)
            if not key or len(key) > 64 or any(not c.isprintable() for c in label):
                raise ValueError("Tags must be printable and contain 1–64 characters")
            labels.setdefault(key, label)
        if not 1 <= len(labels) <= 5:
            raise ValueError("Supply one to five distinct tags")
        return tuple(labels.values())
