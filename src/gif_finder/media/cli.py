"""Print inspection results for a file without writing to the catalog."""

import argparse
import json
import sys
from dataclasses import asdict
from pathlib import Path
from tempfile import TemporaryFile

from gif_finder.config import get_settings

from .inspection import InspectionLimits, MediaInputError, copy_and_hash, inspect_media


def main() -> int:
    parser = argparse.ArgumentParser(description="Inspect a local GIF or WebP and print JSON.")
    parser.add_argument("file", type=Path)
    path = parser.parse_args().file.expanduser()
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
