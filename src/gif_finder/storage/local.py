"""Private, content-addressed storage on the local filesystem."""

import hashlib
import os
import re
import stat
from collections.abc import Iterator
from contextlib import contextmanager
from dataclasses import dataclass
from pathlib import Path
from tempfile import NamedTemporaryFile
from typing import BinaryIO

from gif_finder.media.inspection import Fingerprint, copy_and_hash

_DIGEST = re.compile(r"[0-9a-f]{64}")
_EXTENSION = re.compile(r"[a-z0-9]{1,16}")


class StorageError(RuntimeError):
    """The original could not be stored or its existing copy is unsafe."""


@dataclass(frozen=True)
class StagedOriginal:
    path: Path
    file: BinaryIO
    fingerprint: Fingerprint


def _sync_directory(path: Path) -> None:
    fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
    try:
        os.fsync(fd)
    finally:
        os.close(fd)


def _directory(path: Path, *, create: bool, private: bool = True) -> None:
    if create:
        try:
            path.mkdir(mode=0o700)
        except FileExistsError:
            pass
        else:
            _sync_directory(path.parent)
    info = path.lstat()
    forbidden = 0o077 if private else 0o022
    if not stat.S_ISDIR(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & forbidden:
        raise StorageError(f"Storage directory is not safe: {path.name}")


class LocalStorage:
    backend = "local"

    def __init__(self, root: Path):
        # Resolve ancestors so a configured mount can be used. Validate the managed
        # root itself and all paths beneath it without following symlinks.
        self.root = root.parent.resolve() / root.name

    @contextmanager
    def stage(self, source: BinaryIO, max_bytes: int) -> Iterator[StagedOriginal]:
        self.root.parent.mkdir(parents=True, exist_ok=True)
        _directory(self.root, create=True, private=False)
        incoming = self.root / ".incoming"
        _directory(incoming, create=True)
        with NamedTemporaryFile(mode="w+b", dir=incoming, prefix="import-") as file:
            fingerprint = copy_and_hash(source, file, max_bytes)
            file.flush()
            yield StagedOriginal(Path(file.name), file, fingerprint)

    @staticmethod
    def original_key(digest: str, extension: str) -> str:
        if not _DIGEST.fullmatch(digest) or not _EXTENSION.fullmatch(extension):
            raise StorageError("Invalid original digest or extension")
        return f"originals/{digest[:2]}/{digest[2:4]}/{digest}.{extension}"

    def _original_path(self, key: str, *, create: bool = False) -> Path:
        filename = key.rsplit("/", 1)[-1]
        digest, _, extension = filename.partition(".")
        if key != self.original_key(digest, extension):
            raise StorageError("Invalid original storage key")
        return self._managed_path(key, create=create)

    def _managed_path(self, key: str, *, create: bool = False) -> Path:
        filename = key.rsplit("/", 1)[-1]
        _directory(self.root, create=False, private=False)
        path = self.root
        for part in key.split("/")[:-1]:
            path /= part
            _directory(path, create=create)
        return path / filename

    def _thumbnail_path(self, digest: str, *, create: bool = False) -> Path:
        if not _DIGEST.fullmatch(digest):
            raise StorageError("Invalid thumbnail digest")
        return self._managed_path(f"thumbnails/v1/{digest[:2]}/{digest}.webp", create=create)

    def read_thumbnail(self, digest: str) -> bytes:
        with self._open_private_file(self._thumbnail_path(digest)) as file:
            return file.read()

    def store_thumbnail(self, digest: str, data: bytes) -> None:
        path = self._thumbnail_path(digest, create=True)
        with NamedTemporaryFile(dir=path.parent, prefix="preview-", delete_on_close=False) as file:
            file.write(data)
            file.close()
            os.replace(file.name, path)

    def open_original(self, key: str) -> BinaryIO:
        return self._open_private_file(self._original_path(key))

    @staticmethod
    def _open_private_file(path: Path) -> BinaryIO:
        descriptor = os.open(path, os.O_RDONLY | os.O_NOFOLLOW | os.O_NONBLOCK)
        try:
            info = os.fstat(descriptor)
            if not stat.S_ISREG(info.st_mode) or info.st_uid != os.getuid() or info.st_mode & 0o077:
                raise StorageError("Stored original is not a private regular file")
            return os.fdopen(descriptor, "rb")
        except BaseException:
            os.close(descriptor)
            raise

    def describe_original(self, key: str) -> tuple[Path, os.stat_result]:
        """Validate the original before giving FileResponse access to private storage."""
        path = self._original_path(key)
        with self._open_private_file(path) as file:
            return path, os.fstat(file.fileno())

    def original_exists(self, key: str) -> bool:
        try:
            with self.open_original(key):
                return True
        except FileNotFoundError:
            return False

    def delete_original(self, key: str) -> None:
        """Remove an original by key. Catalog lifecycle rules belong to the caller."""
        try:
            path = self._original_path(key)
            path.unlink()
        except FileNotFoundError:
            return
        _sync_directory(path.parent)

    def commit_original(self, staged: StagedOriginal, extension: str) -> str:
        key = self.original_key(staged.fingerprint.sha256, extension)
        path = self._original_path(key, create=True)
        os.fsync(staged.file.fileno())
        try:
            # A hard link publishes the already-written inode atomically without
            # replacing a file created by another importer.
            os.link(staged.path, path)
        except FileExistsError:
            with self.open_original(key) as existing:
                if (
                    os.fstat(existing.fileno()).st_size != staged.fingerprint.file_size_bytes
                    or hashlib.file_digest(existing, "sha256").hexdigest()
                    != staged.fingerprint.sha256
                ):
                    raise StorageError("Existing original does not match its storage key")
        _sync_directory(path.parent)
        return key
