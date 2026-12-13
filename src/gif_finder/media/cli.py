"""Inspect a file locally or upload it to the catalog API."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryFile

import httpx

from gif_finder.config import get_settings

from .inspection import InspectionLimits, MediaInputError, copy_and_hash, inspect_media


def _upload(path: Path, tags: list[str], api_url: str) -> int:
    try:
        if not path.is_file():
            raise MediaInputError("Expected a regular file")
        with path.open("rb") as source, httpx.Client(timeout=120, trust_env=False) as client:
            response = client.post(
                f"{api_url.rstrip('/')}/api/v1/media",
                files={"file": (path.name, source)},
                data={"tags": tags},
            )
    except (MediaInputError, OSError, httpx.RequestError, httpx.InvalidURL) as exc:
        print(f"Upload failed: {exc}", file=sys.stderr)
        return 1

    try:
        result = response.json()
    except ValueError:
        print(
            f"Upload failed (HTTP {response.status_code}): {response.reason_phrase}",
            file=sys.stderr,
        )
        return 1
    if response.status_code != 201 or not isinstance(result, dict) or "media_id" not in result:
        detail = (
            result.get("detail", response.reason_phrase) if isinstance(result, dict) else result
        )
        message = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
        print(f"Upload failed (HTTP {response.status_code}): {message}", file=sys.stderr)
        return 1

    print(json.dumps(result, indent=2))
    return 0


def _inspect(path: Path) -> int:
    limits = InspectionLimits.from_settings(get_settings())
    try:
        if not path.is_file():
            raise MediaInputError("Expected a regular file")
        with path.open("rb") as source, TemporaryFile() as snapshot:
            fingerprint = copy_and_hash(source, snapshot, limits.max_bytes)
            snapshot.flush()
            inspection = inspect_media(snapshot, limits)
    except (MediaInputError, OSError) as exc:
        print(f"Inspection failed: {exc}", file=sys.stderr)
        return 1

    print(
        json.dumps(
            {
                "original_filename": path.name,
                **asdict(fingerprint),
                **inspection.model_dump(mode="json"),
            },
            indent=2,
        )
    )
    return 0


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect or upload a local GIF or WebP.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("file", type=Path, nargs="?", help="Inspect the file locally")
    mode.add_argument("--upload", metavar="FILE", type=Path, help="Upload the file to the API")
    parser.add_argument(
        "--tag", action="append", help="Upload tag, repeatable (default: cli-upload)"
    )
    parser.add_argument(
        "--api-url", default=None, help="Upload API base URL (default: http://localhost:8050)"
    )
    args = parser.parse_args()
    if args.upload is not None:
        return _upload(
            args.upload.expanduser(),
            args.tag or ["cli-upload"],
            args.api_url or "http://localhost:8050",
        )
    if args.tag or args.api_url is not None:
        parser.error("--tag and --api-url require --upload")
    return _inspect(args.file.expanduser())
