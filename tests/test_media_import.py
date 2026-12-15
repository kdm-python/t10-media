import hashlib
import json
import stat
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from io import BytesIO
from pathlib import Path
from threading import Barrier

import pytest
from PIL import Image
from pydantic import ValidationError
from sqlalchemy import event
from sqlmodel import Session, select

from gif_finder.config import PROJECT_ROOT, Settings
from gif_finder.media.inspection import MediaInputError
from gif_finder.models import Media, MediaFile, MediaTag, Tag
from gif_finder.schemas.imports import ImportMetadata
from gif_finder.services import ingestion
from gif_finder.services.ingestion import DuplicateMediaError, MediaIngestor
from gif_finder.storage.local import StorageError


def image_bytes(format, *, animate=True, loop=0):
    with BytesIO() as content, Image.new("RGBA", (12, 8), "red") as first:
        with Image.new("RGBA", first.size, "blue") as second:
            first.putpixel((0, 0), (0, 0, 0, 0))
            options = (
                dict(save_all=True, append_images=[second], duration=[40, 80], loop=loop)
                if animate
                else {}
            )
            first.save(content, format=format, **options)
            return content.getvalue()


def run_cli(path: Path):
    return subprocess.run(
        [sys.executable, str(PROJECT_ROOT / "inspect_media.py"), "--inspect", str(path)],
        capture_output=True,
        text=True,
        check=False,
    )


@pytest.mark.parametrize(
    ("format", "loop", "loop_mode"), [("GIF", 0, "infinite"), ("WEBP", 2, "finite")]
)
def test_cli_reads_animation_and_content_signature(tmp_path, settings, format, loop, loop_mode):
    path = tmp_path / "mislabelled.bin"
    content = image_bytes(format, loop=loop)
    path.write_bytes(content)
    run = run_cli(path)
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert result["format"] == format.lower()
    assert result["sha256"] == hashlib.sha256(content).hexdigest()
    assert result["original_filename"] == path.name
    assert result["aspect_ratio"] == "3:2"
    assert result["is_animated"]
    assert result["has_transparency"]
    assert result["frame_durations_ms"] == [40, 80]
    assert result["duration_ms"] == 120
    assert result["average_fps"] == pytest.approx(16.6666667)
    assert result["loop_mode"] == loop_mode
    assert result["loop_count_raw"] == loop
    assert not settings.media_root.exists()
    assert not settings.sqlite_db_path.exists()


def test_static_webp_has_no_animation_timing(tmp_path):
    path = tmp_path / "still.webp"
    path.write_bytes(image_bytes("WEBP", animate=False))
    run = run_cli(path)
    assert run.returncode == 0, run.stderr
    result = json.loads(run.stdout)
    assert not result["is_animated"]
    assert result["frame_count"] == 1
    assert result["duration_ms"] is None
    assert result["average_fps"] is None
    assert result["loop_mode"] == "once"


@pytest.mark.parametrize("format", ["GIF", "WEBP"])
def test_truncated_later_frame_rejected(tmp_path, format):
    path = tmp_path / f"truncated.{format.lower()}"
    path.write_bytes(image_bytes(format)[:-10])
    run = run_cli(path)
    assert run.returncode == 1
    assert "Truncated" in run.stderr
    assert not run.stdout


def test_test_data_path_takes_effect_when_data_path_is_blank(monkeypatch, tmp_path):
    monkeypatch.setenv("DATA_PATH", "")
    monkeypatch.setenv("TEST_DATA_PATH", str(tmp_path))
    assert Settings(_env_file=None).media_root == tmp_path


def test_import_persists_original_and_catalog(engine, settings):
    ingestor = MediaIngestor(engine, settings)
    content = image_bytes("WEBP")
    data = ImportMetadata(tags=["  Laugh ", "laugh", "Dance"])
    result = ingestor.ingest(
        BytesIO(content), data, original_filename=r"C:\fakepath\happy_dance.webp"
    )
    with ingestor.storage.open_original(result.storage_key) as file:
        assert file.read() == content
    path = settings.media_root / result.storage_key
    assert result.storage_key.endswith(f"{hashlib.sha256(content).hexdigest()}.webp")
    assert stat.S_IMODE(path.stat().st_mode) == 0o600
    assert stat.S_IMODE(path.parent.stat().st_mode) == 0o700
    assert not list((settings.media_root / ".incoming").iterdir())
    with Session(engine) as session:
        stored = session.get(Media, result.media_id)
        assert stored.original_filename == "happy_dance.webp"
        assert stored.frame_count == 2
        assert stored.duration_ms == 120
        assert session.exec(select(MediaFile)).one().storage_key == result.storage_key
        assert len(session.exec(select(MediaTag)).all()) == 2
        assert {tag.normalized_name for tag in session.exec(select(Tag))} == {"laugh", "dance"}

    with pytest.raises(DuplicateMediaError) as duplicate:
        ingestor.ingest(BytesIO(content), ImportMetadata(tags=["other"]))
    assert duplicate.value.media_id == result.media_id
    assert not list((settings.media_root / ".incoming").iterdir())


def test_invalid_media_and_limits_clean_up_staging(engine, settings):
    settings.media_max_frames = 1
    ingestor = MediaIngestor(engine, settings)
    data = ImportMetadata(tags=["dance"])
    with pytest.raises(MediaInputError, match="frame count"):
        ingestor.ingest(BytesIO(image_bytes("GIF")), data)
    with pytest.raises(MediaInputError, match="Unsupported"):
        ingestor.ingest(BytesIO(b"plain text"), data, original_filename="fake.webp")
    with Session(engine) as session:
        assert not session.exec(select(Media)).all()
    assert not list((settings.media_root / ".incoming").iterdir())
    assert not (settings.media_root / "originals").exists()


def test_stream_byte_limit_and_required_tags(engine, settings):
    for tags in ([" "], [], ["one", "two", "three", "four", "five", "six"]):
        with pytest.raises(ValidationError):
            ImportMetadata(tags=tags)
    settings.media_max_bytes = 10
    with pytest.raises(MediaInputError, match="10-byte limit"):
        MediaIngestor(engine, settings).ingest(
            BytesIO(image_bytes("GIF")), ImportMetadata(tags=["dance"])
        )
    assert not list((settings.media_root / ".incoming").iterdir())


def test_reimport_recovers_original_after_failed_database_commit(engine, settings):
    ingestor = MediaIngestor(engine, settings)
    data = ImportMetadata(tags=["dance"])
    content = image_bytes("GIF")
    key = ingestor.storage.original_key(hashlib.sha256(content).hexdigest(), "gif")

    def fail_commit(session):
        raise RuntimeError("Simulated database failure")

    event.listen(Session, "before_commit", fail_commit)
    try:
        with pytest.raises(RuntimeError, match="Simulated database failure"):
            ingestor.ingest(BytesIO(content), data)
    finally:
        event.remove(Session, "before_commit", fail_commit)
    assert ingestor.storage.original_exists(key)
    with Session(engine) as session:
        assert not session.exec(select(Media)).all()
        assert not session.exec(select(Tag)).all()
    result = ingestor.ingest(BytesIO(content), data)
    assert result.storage_key == key


def test_managed_storage_rejects_symlink(engine, settings, tmp_path):
    outside = tmp_path / "outside"
    outside.mkdir()
    settings.media_root.mkdir(mode=0o700)
    (settings.media_root / "originals").symlink_to(outside, target_is_directory=True)
    ingestor = MediaIngestor(engine, settings)
    with pytest.raises(StorageError, match="not safe"):
        ingestor.ingest(BytesIO(image_bytes("WEBP")), ImportMetadata(tags=["dance"]))
    assert not list(outside.iterdir())
    assert not list((settings.media_root / ".incoming").iterdir())


def test_concurrent_duplicate_returns_existing_id(engine, settings, monkeypatch):
    ingestor = MediaIngestor(engine, settings)
    data = ImportMetadata(tags=["dance"])
    content = image_bytes("WEBP")
    barrier = Barrier(2, timeout=5)
    actual_inspection = ingestion.inspect_media

    def inspect_together(file, limits):
        result = actual_inspection(file, limits)
        barrier.wait()
        return result

    monkeypatch.setattr(ingestion, "inspect_media", inspect_together)

    def run_import():
        try:
            return ingestor.ingest(BytesIO(content), data)
        except DuplicateMediaError as exc:
            return exc

    with ThreadPoolExecutor(max_workers=2) as pool:
        outcomes = [pool.submit(run_import) for _ in range(2)]
        results = [future.result(timeout=10) for future in outcomes]
    assert sum(isinstance(result, DuplicateMediaError) for result in results) == 1
    assert results[0].media_id == results[1].media_id
    with Session(engine) as session:
        assert len(session.exec(select(Media)).all()) == 1
        assert len(session.exec(select(MediaFile)).all()) == 1
