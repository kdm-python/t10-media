"""Editable metadata accepted when importing an original."""

from typing import Annotated
from unicodedata import normalize
from uuid import UUID

from pydantic import AfterValidator, BaseModel, BeforeValidator, ConfigDict, Field, HttpUrl


def is_safe_filename(name: str) -> bool:
    return bool(
        name.strip()
        and name.strip() not in {".", ".."}
        and "/" not in name
        and "\\" not in name
        and name.isprintable()
    )


def _validate_filename(name: str) -> str:
    if not is_safe_filename(name):
        raise ValueError("Provide a valid filename without directory separators")
    return name


Filename = Annotated[str, Field(min_length=1, max_length=255), AfterValidator(_validate_filename)]


def normalize_tag(value: str) -> str:
    return normalize("NFKC", value).strip().casefold()


def _clean_tag(value):
    if not isinstance(value, str):
        return value
    label = normalize("NFKC", value).strip()
    if not 1 <= len(normalize_tag(label)) <= 64 or not label.isprintable():
        raise ValueError("Tags must be printable and contain 1–64 characters")
    return label


TagName = Annotated[str, Field(min_length=1, max_length=64), BeforeValidator(_clean_tag)]


def _distinct_tags(values):
    if not isinstance(values, (tuple, list)) or not all(isinstance(v, str) for v in values):
        return values
    labels: dict[str, str] = {}
    for value in values:
        label = _clean_tag(value)
        labels.setdefault(normalize_tag(label), label)
    return tuple(labels.values())


TagSet = Annotated[
    tuple[TagName, ...], Field(min_length=1, max_length=5), BeforeValidator(_distinct_tags)
]


class EditableMetadata(BaseModel):
    model_config = ConfigDict(frozen=True, extra="forbid")

    author_id: UUID | None = None
    title: str | None = Field(default=None, max_length=255)
    description: str | None = Field(default=None, max_length=10_000)
    source_url: HttpUrl | None = None


class ImportMetadata(EditableMetadata):
    tags: TagSet
