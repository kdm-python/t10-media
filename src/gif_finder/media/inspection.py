"""Bounded media inspection shared by ingestion and the CLI."""

import hashlib
import json
import subprocess
import sys
from dataclasses import asdict, dataclass
from datetime import datetime
from typing import BinaryIO, Literal

from pydantic import BaseModel

from gif_finder.config import Settings


class MediaInputError(ValueError):
    """The supplied content is empty, invalid, unsupported, or exceeds a limit."""


class MediaTooLargeError(MediaInputError):
    """The original's byte size exceeds the configured limit."""


class UnsupportedMediaError(MediaInputError):
    """The original's content is not GIF or WebP."""


@dataclass(frozen=True)
class InspectionLimits:
    max_bytes: int
    max_dimension: int
    max_frames: int
    max_decoded_pixels: int
    timeout_seconds: int

    @classmethod
    def from_settings(cls, settings: Settings) -> "InspectionLimits":
        return cls(
            settings.media_max_bytes,
            settings.media_max_dimension,
            settings.media_max_frames,
            settings.media_max_decoded_pixels,
            settings.media_inspection_timeout_seconds,
        )

    def check_dimensions(self, width: int, height: int) -> None:
        if min(width, height) < 1 or max(width, height) > self.max_dimension:
            raise MediaInputError("Media canvas dimensions exceed the configured limit")

    def check_work(self, width: int, height: int, frames: int) -> None:
        self.check_dimensions(width, height)
        if not 1 <= frames <= self.max_frames:
            raise MediaInputError("Media frame count is invalid or exceeds the configured limit")
        if width * height * frames > self.max_decoded_pixels:
            raise MediaInputError("Media exceeds the configured total decoded pixel limit")


class Inspection(BaseModel):
    format: Literal["gif", "webp"]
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
    loop_mode: Literal["once", "finite", "infinite", "unknown"]
    loop_count_raw: int | None
    has_transparency: bool
    extractor_name: str = "Pillow"
    extractor_version: str
    metadata_schema_version: int = 1
    extracted_at: datetime
    aspect_ratio: str
    orientation: Literal["portrait", "landscape", "square"]
    frame_durations_ms: list[int | None]
    warnings: list[str]


@dataclass(frozen=True)
class Fingerprint:
    sha256: str
    file_size_bytes: int


def copy_and_hash(source: BinaryIO, destination: BinaryIO, max_bytes: int) -> Fingerprint:
    digest = hashlib.sha256()
    size = 0
    while chunk := source.read(1024 * 1024):
        size += len(chunk)
        if size > max_bytes:
            raise MediaTooLargeError(f"Media exceeds the configured {max_bytes}-byte limit")
        digest.update(chunk)
        destination.write(chunk)
    if not size:
        raise MediaInputError("Media is empty")
    return Fingerprint(digest.hexdigest(), size)


def inspect_media(file: BinaryIO, limits: InspectionLimits) -> Inspection:
    """Inspect a staged, seekable file in a process that can be killed on timeout."""
    file.seek(0)
    try:
        result = subprocess.run(
            [
                sys.executable,
                "-m",
                "gif_finder.media.pillow_worker",
                json.dumps(asdict(limits)),
            ],
            stdin=file,
            capture_output=True,
            timeout=limits.timeout_seconds,
            check=False,
        )
    except subprocess.TimeoutExpired as exc:
        raise MediaInputError("Media inspection timed out") from exc

    if result.returncode == 3:
        raise UnsupportedMediaError(result.stdout.decode().strip())
    if result.returncode == 2:
        raise MediaInputError(result.stdout.decode().strip())
    if result.returncode:
        raise MediaInputError("Media decoder failed")
    return Inspection.model_validate_json(result.stdout)
