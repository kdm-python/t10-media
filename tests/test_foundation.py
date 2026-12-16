from datetime import datetime, timedelta, timezone
from uuid import uuid4

import pytest
from alembic import command
from fastapi.testclient import TestClient
from pydantic import ValidationError
from sqlalchemy import inspect, text
from sqlalchemy.exc import IntegrityError, StatementError
from sqlmodel import Session, select

from gif_finder.app import create_app
from gif_finder.config import PROJECT_ROOT, Settings
from gif_finder.models import Author, Media, MediaFile, MediaTag, Tag


def make_media(**changes):
    fields = dict(
        sha256="a" * 64,
        original_filename="happy_dance_1.webp",
        format="webp",
        mime_type="image/webp",
        file_size_bytes=1234,
        width=320,
        height=240,
        frame_count=1,
        is_animated=False,
        extractor_name="fixture",
        extractor_version="1",
    )
    return Media(**(fields | changes))


def test_configuration(settings):
    assert settings.database_url.database == str(settings.sqlite_db_path)
    assert settings.data_path.is_absolute()
    assert not settings.data_path.exists()
    relative = Settings(_env_file=None, sqlite_db_path="data/relative.db")
    assert relative.sqlite_db_path == PROJECT_ROOT / "data/relative.db"
    with pytest.raises(ValidationError):
        Settings(_env_file=None, mode="production")
    with pytest.raises(ValidationError):
        Settings(_env_file=None, log_level="invalid")


def test_migration_schema_and_pragmas(engine, migration_config):
    assert set(inspect(engine).get_table_names()) == {
        "author",
        "media",
        "media_file",
        "tag",
        "media_tag",
        "alembic_version",
    }
    with engine.connect() as connection:
        assert connection.scalar(text("PRAGMA foreign_keys")) == 1
        assert connection.scalar(text("PRAGMA journal_mode")) == "wal"
        assert connection.scalar(text("PRAGMA busy_timeout")) == 5000
    command.check(migration_config)
    command.upgrade(migration_config, "head")


def test_catalog_filename_migration_backfills_without_losing_references(engine, migration_config):
    with Session(engine) as session:
        media = make_media()
        tag = Tag(name="Dance", normalized_name="dance")
        media_id, tag_id = media.id, tag.id
        session.add_all([media, tag])
        session.flush()
        session.add_all(
            [
                MediaTag(media_id=media_id, tag_id=tag_id),
                MediaFile(media_id=media_id, storage_key="originals/aa/file.webp"),
            ]
        )
        session.commit()

    command.downgrade(migration_config, "b20678293f4d")
    command.upgrade(migration_config, "head")
    with Session(engine) as session:
        result = session.get(Media, media_id)
        assert result.filename == result.original_filename == "happy_dance_1.webp"
        assert session.get(MediaTag, (media_id, tag_id)) is not None
        assert session.exec(select(MediaFile)).one().storage_key == "originals/aa/file.webp"


def test_catalog_roundtrip_and_cascades(engine):
    instant = datetime(2026, 1, 2, 12, tzinfo=timezone(timedelta(hours=2)))
    with Session(engine) as session:
        author = Author(discord_username="creator")
        tag = Tag(name="Dance", normalized_name="dance")
        session.add_all([author, tag])
        session.commit()
        media = make_media(author_id=author.id, extracted_at=instant)
        session.add(media)
        session.commit()
        session.add_all(
            [
                MediaTag(media_id=media.id, tag_id=tag.id),
                MediaFile(media_id=media.id, storage_key="originals/aa/file.webp"),
            ]
        )
        session.commit()
        session.expire_all()
        loaded = session.get(Media, media.id)
        assert loaded is not None
        assert loaded.original_filename == "happy_dance_1.webp"
        assert loaded.extracted_at == instant.astimezone(timezone.utc)
        assert loaded.extracted_at.tzinfo is not None
        assert session.exec(select(Media).where(Media.original_filename.contains("dance"))).one()
        session.delete(tag)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.delete(author)
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.delete(media)
        session.commit()
        assert session.exec(select(MediaTag)).all() == []
        assert session.exec(select(MediaFile)).all() == []
        assert session.get(Tag, tag.id)


@pytest.mark.parametrize(
    "change",
    [
        {"width": 0},
        {"file_size_bytes": -1},
        {"frame_count": 0},
        {"duration_ms": 0},
        {"sha256": "short"},
        {"average_fps": -1},
        {"loop_mode": "invalid"},
        {"min_frame_duration_ms": 100, "max_frame_duration_ms": 10},
        {"author_id": uuid4()},
    ],
)
def test_media_constraints(engine, change):
    with Session(engine) as session:
        session.add(make_media(**change))
        with pytest.raises(IntegrityError):
            session.commit()


def test_uniqueness(engine):
    with Session(engine) as session:
        session.add(make_media())
        session.commit()
        session.add(make_media())
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.add(Tag(name="Dance", normalized_name="dance"))
        session.commit()
        session.add(Tag(name="DANCE", normalized_name="dance"))
        with pytest.raises(IntegrityError):
            session.commit()


def test_naive_timestamp_rejected(engine):
    with Session(engine) as session:
        session.add(make_media(extracted_at=datetime(2026, 1, 1)))
        with pytest.raises(StatementError, match="timezone-aware"):
            session.commit()


def test_health_and_shutdown(settings, migration_config):
    command.upgrade(migration_config, "head")
    app = create_app(settings)
    with TestClient(app) as client:
        response = client.get("/health")
        assert response.json() == {"status": "ok"}
        assert len(response.headers["X-Request-ID"]) == 32
        assert client.get("/openapi.json").status_code == 200
    assert not settings.data_path.exists()


def test_migration_downgrade(migration_config, settings):
    from gif_finder.db import create_db_engine

    command.upgrade(migration_config, "head")
    command.downgrade(migration_config, "base")
    engine = create_db_engine(settings)
    try:
        assert set(inspect(engine).get_table_names()) == {"alembic_version"}
    finally:
        engine.dispose()
    command.upgrade(migration_config, "head")


def test_file_and_link_uniqueness(engine):
    with Session(engine) as session:
        media = make_media()
        tag = Tag(name="dance", normalized_name="dance")
        session.add_all([media, tag])
        session.commit()
        session.add(MediaFile(media_id=media.id, storage_key="originals/first.webp"))
        session.add(MediaTag(media_id=media.id, tag_id=tag.id))
        session.commit()
        session.add(MediaFile(media_id=media.id, storage_key="originals/second.webp"))
        with pytest.raises(IntegrityError):
            session.commit()
        session.rollback()
        session.add(MediaTag(media_id=media.id, tag_id=tag.id))
        with pytest.raises(IntegrityError):
            session.commit()


def test_logging_bridge():
    import logging

    from loguru import logger

    from gif_finder.logging import configure_logging, get_logger

    configure_logging("INFO")
    messages = []
    sink = logger.add(lambda message: messages.append(message.record))
    try:
        get_logger("inspection").info("Inspector ready")
        logging.getLogger("third_party").warning("A library warning")
        assert [(m["extra"]["component"], m["message"]) for m in messages] == [
            ("inspection", "Inspector ready"),
            ("third_party", "A library warning"),
        ]
    finally:
        logger.remove(sink)
