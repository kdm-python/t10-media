"""Check stream boundaries before decoding GIF and WebP data with Pillow."""

from typing import BinaryIO

from .inspection import InspectionLimits, MediaInputError, UnsupportedMediaError


def _read(file: BinaryIO, count: int) -> bytes:
    data = file.read(count)
    if len(data) != count:
        raise MediaInputError("Truncated media container")
    return data


def _gif_color_table(file: BinaryIO, flags: int) -> None:
    if flags & 0x80:
        _read(file, 3 * (2 << (flags & 7)))


def _gif_sub_blocks(file: BinaryIO) -> None:
    while size := _read(file, 1)[0]:
        _read(file, size)


def _gif_frames(file: BinaryIO, limits: InspectionLimits) -> int:
    header = _read(file, 13)
    width = int.from_bytes(header[6:8], "little")
    height = int.from_bytes(header[8:10], "little")
    limits.check_dimensions(width, height)
    _gif_color_table(file, header[10])
    frames = 0
    while True:
        marker = _read(file, 1)
        if marker == b"\x3b":
            if frames:
                return frames
            raise MediaInputError("GIF contains no frames")
        if marker == b"\x21":
            _read(file, 1)  # Extension label
            _gif_sub_blocks(file)
        elif marker == b"\x2c":
            descriptor = _read(file, 9)
            left, top, frame_width, frame_height = (
                int.from_bytes(descriptor[i : i + 2], "little") for i in (0, 2, 4, 6)
            )
            if (
                not frame_width
                or not frame_height
                or (left + frame_width > width or top + frame_height > height)
            ):
                raise MediaInputError("GIF frame exceeds the declared canvas")
            frames += 1
            limits.check_work(width, height, frames)
            _gif_color_table(file, descriptor[8])
            _read(file, 1)  # LZW minimum code size
            _gif_sub_blocks(file)
        else:
            raise MediaInputError("Invalid block in GIF container")


def _webp_frames(file: BinaryIO, size: int, limits: InspectionLimits) -> int:
    header = _read(file, 12)
    end = 8 + int.from_bytes(header[4:8], "little")
    if not 20 <= end <= size:
        raise MediaInputError("Truncated or invalid WebP container")
    frames = 0
    width = height = 0
    extended = False
    while file.tell() < end:
        chunk = _read(file, 8)
        length = int.from_bytes(chunk[4:8], "little")
        next_chunk = file.tell() + length + (length % 2)
        if next_chunk > end:
            raise MediaInputError("Truncated WebP chunk")
        kind = chunk[:4]
        if kind == b"VP8X" and length == 10:
            extended = True
            data = _read(file, 10)
            width = 1 + int.from_bytes(data[4:7], "little")
            height = 1 + int.from_bytes(data[7:10], "little")
            limits.check_dimensions(width, height)
        elif kind == b"ANMF":
            frames += 1
            limits.check_work(width, height, frames)
        elif not extended and kind == b"VP8 " and length >= 10:
            data = _read(file, 10)
            width = int.from_bytes(data[6:8], "little") & 0x3FFF
            height = int.from_bytes(data[8:10], "little") & 0x3FFF
            limits.check_dimensions(width, height)
        elif not extended and kind == b"VP8L" and length >= 5:
            data = _read(file, 5)
            packed_dimensions = int.from_bytes(data[1:5], "little")
            width = 1 + (packed_dimensions & 0x3FFF)
            height = 1 + ((packed_dimensions >> 14) & 0x3FFF)
            limits.check_dimensions(width, height)
        file.seek(next_chunk)
    limits.check_work(width, height, max(frames, 1))
    return max(frames, 1)


def identify(file: BinaryIO, limits: InspectionLimits) -> tuple[str, int]:
    file.seek(0, 2)
    size = file.tell()
    if size > limits.max_bytes:
        raise MediaInputError("Media exceeds the configured byte limit")
    file.seek(0)
    header = file.read(12)
    file.seek(0)
    if header.startswith((b"GIF87a", b"GIF89a")):
        return "GIF", _gif_frames(file, limits)
    if header.startswith(b"RIFF") and header[8:12] == b"WEBP":
        return "WEBP", _webp_frames(file, size, limits)
    raise UnsupportedMediaError("Unsupported media content. Expected GIF or WebP")
