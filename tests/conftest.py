import pytest
from alembic import command
from alembic.config import Config

from gif_finder.config import PROJECT_ROOT, Settings, get_settings
from gif_finder.db import create_db_engine


@pytest.fixture
def settings(tmp_path, monkeypatch):
    monkeypatch.setenv("SQLITE_DB_PATH", str(tmp_path / "db" / "catalog.db"))
    monkeypatch.setenv("DATA_PATH", str(tmp_path / "external-media"))
    monkeypatch.setenv("MODE", "test")
    get_settings.cache_clear()
    value = Settings(_env_file=None)
    yield value
    get_settings.cache_clear()


@pytest.fixture
def migration_config(settings):
    return Config(str(PROJECT_ROOT / "alembic.ini"))


@pytest.fixture
def engine(settings, migration_config):
    command.upgrade(migration_config, "head")
    value = create_db_engine(settings)
    yield value
    value.dispose()
