"""Explicit local configuration; production deployment is intentionally deferred."""

from functools import lru_cache
from pathlib import Path
from typing import Literal

from pydantic import field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(env_file=PROJECT_ROOT / ".env", extra="ignore")

    mode: Literal["test"] = "test"
    sqlite_db_path: Path = Path("data/giffinder.db")
    data_path: Path = Path("~/.t10-media")
    # Reserved for test fixtures/scratch data, not application media storage.
    test_data_path: Path = Path("data")
    log_level: str = "INFO"

    @field_validator("sqlite_db_path", "data_path", "test_data_path", mode="after")
    @classmethod
    def resolve_path(cls, value: Path) -> Path:
        value = value.expanduser()
        return (PROJECT_ROOT / value).resolve() if not value.is_absolute() else value.resolve()

    @field_validator("log_level")
    @classmethod
    def validate_level(cls, value: str) -> str:
        value = value.upper()
        if value not in {"TRACE", "DEBUG", "INFO", "SUCCESS", "WARNING", "ERROR", "CRITICAL"}:
            raise ValueError("Unsupported logging level")
        return value

    @property
    def database_url(self) -> URL:
        return URL.create("sqlite+pysqlite", database=str(self.sqlite_db_path))


@lru_cache
def get_settings() -> Settings:
    return Settings()
