"""Inspect, upload or look up media from the command line."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryFile
from uuid import UUID

import httpx

from gif_finder.config import get_settings

from .inspection import InspectionLimits, MediaInputError, copy_and_hash, inspect_media

MEDIA_API = "/api/v1/media"


def _upload(client: httpx.Client, path: Path, tags: list[str]) -> httpx.Response:
    if not path.is_file():
        raise MediaInputError("Expected a regular file")
    with path.open("rb") as source:
        return client.post(MEDIA_API, files={"file": (path.name, source)}, data={"tags": tags})


def _catalog_request(args: argparse.Namespace) -> int:
    action = "Upload" if args.upload else "Catalog lookup"
    try:
        with httpx.Client(
            base_url=args.api_url or "http://localhost:8050", timeout=120, trust_env=False
        ) as client:
            if args.upload:
                response = _upload(
                    client, args.upload.expanduser(), args.upload_tag or ["cli-upload"]
                )
                status, key = 201, "media_id"
            elif args.media_id:
                response = client.get(f"{MEDIA_API}/{args.media_id}")
                status, key = 200, "media_id"
            else:
                params = {"tag": args.tag}
                if args.limit is not None:
                    params["limit"] = args.limit
                if args.offset is not None:
                    params["offset"] = args.offset
                response = client.get(MEDIA_API, params=params)
                status, key = 200, "items"
    except (MediaInputError, OSError, httpx.RequestError, httpx.InvalidURL) as exc:
        print(f"{action} failed: {exc}", file=sys.stderr)
        return 1

    try:
        result = response.json()
    except ValueError:
        print(
            f"{action} failed (HTTP {response.status_code}): {response.reason_phrase}",
            file=sys.stderr,
        )
        return 1
    if response.status_code != status or not isinstance(result, dict) or key not in result:
        detail = (
            result.get("detail", response.reason_phrase) if isinstance(result, dict) else result
        )
        message = detail if isinstance(detail, str) else json.dumps(detail, ensure_ascii=False)
        print(f"{action} failed (HTTP {response.status_code}): {message}", file=sys.stderr)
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
    parser = argparse.ArgumentParser(description="Inspect, upload or find GIF and WebP media.")
    mode = parser.add_mutually_exclusive_group(required=True)
    mode.add_argument("--inspect", metavar="FILE", type=Path, help="Inspect the file locally")
    mode.add_argument("--upload", metavar="FILE", type=Path, help="Upload the file to the API")
    mode.add_argument("--tag", metavar="TAG", help="List catalog records with this tag")
    mode.add_argument("--media-id", metavar="ID", type=UUID, help="Retrieve one catalog record")
    parser.add_argument(
        "--upload-tag", action="append", help="Upload tag, repeatable (default: cli-upload)"
    )
    parser.add_argument("--api-url", help="Catalog API base URL (default: http://localhost:8050)")
    parser.add_argument("--limit", type=int, help="Page size for --tag (default: 50)")
    parser.add_argument("--offset", type=int, help="Result offset for --tag (default: 0)")
    args = parser.parse_args()
    if args.upload_tag and args.upload is None:
        parser.error("--upload-tag requires --upload")
    if (args.limit is not None or args.offset is not None) and args.tag is None:
        parser.error("--limit and --offset require --tag")
    if args.inspect is not None:
        if args.api_url is not None:
            parser.error("--inspect runs locally and takes no API URL")
        return _inspect(args.inspect.expanduser())
    return _catalog_request(args)
