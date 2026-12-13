"""Decode each frame in an isolated process and summarize its metadata."""

import json
import sys
import warnings
from datetime import datetime, timezone
from math import gcd
from typing import BinaryIO

from PIL import Image, __version__

from .containers import identify
from .inspection import Inspection, InspectionLimits, MediaInputError, UnsupportedMediaError


def examine(file: BinaryIO, limits: InspectionLimits) -> Inspection:
    detected, frame_count = identify(file, limits)
    file.seek(0)
    with Image.open(file, formats=[detected]) as image:
        width, height = image.size
        limits.check_work(width, height, frame_count)
        animated = frame_count > 1
        loop = image.info.get("loop") if animated else None
        has_transparency = False
        delays = []
        for frame in range(frame_count):
            image.seek(frame)
            image.load()
            if animated:
                delays.append(image.info.get("duration"))
            if not has_transparency and ("A" in image.getbands() or "transparency" in image.info):
                with image.convert("RGBA") as rgba:
                    has_transparency = rgba.getchannel("A").getextrema()[0] < 255
        try:
            image.seek(frame_count)
        except EOFError:
            pass
        else:
            raise MediaInputError("Decoded frames do not match the media container")

    notes = []
    duration = variability = minimum = maximum = None
    if animated:
        known_delays = [delay for delay in delays if delay is not None]
        if len(known_delays) != frame_count:
            notes.append("Frame timing is missing for at least one frame")
        else:
            duration = sum(known_delays) or None
            minimum, maximum = min(known_delays), max(known_delays)
            variability = minimum != maximum
        if 0 in known_delays:
            notes.append("Zero frame delays are encoded; playback timing may vary by viewer")

    if not animated or (detected == "GIF" and loop is None) or (detected == "WEBP" and loop == 1):
        loop_mode = "once"
    elif loop == 0:
        loop_mode = "infinite"
    elif loop is not None:
        loop_mode = "finite"
    else:
        loop_mode = "unknown"

    divisor = gcd(width, height)
    return Inspection(
        format="gif" if detected == "GIF" else "webp",
        mime_type=f"image/{detected.lower()}",
        width=width,
        height=height,
        is_animated=animated,
        frame_count=frame_count,
        duration_ms=duration,
        average_fps=frame_count * 1000 / duration if duration else None,
        has_variable_frame_timing=variability,
        min_frame_duration_ms=minimum,
        max_frame_duration_ms=maximum,
        loop_mode=loop_mode,
        loop_count_raw=loop,
        has_transparency=has_transparency,
        extractor_version=__version__,
        extracted_at=datetime.now(timezone.utc),
        aspect_ratio=f"{width // divisor}:{height // divisor}",
        orientation="square" if width == height else "landscape" if width > height else "portrait",
        frame_durations_ms=delays,
        warnings=notes,
    )


def main() -> int:
    limits = InspectionLimits(**json.loads(sys.argv[1]))
    try:
        with warnings.catch_warnings():
            warnings.simplefilter("error", Image.DecompressionBombWarning)
            inspection = examine(sys.stdin.buffer, limits)
    except UnsupportedMediaError as exc:
        print(exc)
        return 3
    except MediaInputError as exc:
        print(exc)
        return 2
    except (
        OSError,
        EOFError,
        SyntaxError,
        ValueError,
        Image.DecompressionBombError,
        Image.DecompressionBombWarning,
    ):
        print("Malformed media or a frame could not be decoded")
        return 2
    print(inspection.model_dump_json())
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
