"""Explicit local configuration; production deployment is intentionally deferred."""

from functools import lru_cache
from pathlib import Path
from typing import Annotated, Literal

from pydantic import Field, field_validator
from pydantic_settings import BaseSettings, SettingsConfigDict
from sqlalchemy import URL

PROJECT_ROOT = Path(__file__).resolve().parents[2]
PositiveInt = Annotated[int, Field(gt=0)]


class Settings(BaseSettings):
    model_config = SettingsConfigDict(
        env_file=PROJECT_ROOT / ".env", env_ignore_empty=True, extra="ignore"
    )

    mode: Literal["test"] = "test"
    sqlite_db_path: Path = Path("data/giffinder.db")
    data_path: Path | None = None
    test_data_path: Path = Path("~/.t10-media")
    log_level: str = "INFO"
    media_max_bytes: PositiveInt = 64 * 1024 * 1024
    media_max_dimension: PositiveInt = 4096
    media_max_frames: PositiveInt = 2000
    media_max_decoded_pixels: PositiveInt = 500_000_000
    media_inspection_timeout_seconds: PositiveInt = 30
    import_max_concurrent: PositiveInt = 4
    import_upload_timeout_seconds: PositiveInt = 60
    import_download_timeout_seconds: PositiveInt = 30

    @field_validator("sqlite_db_path", "data_path", "test_data_path", mode="after")
    @classmethod
    def resolve_path(cls, value: Path | None) -> Path | None:
        if value is None:
            return None
        value = value.expanduser()
        return PROJECT_ROOT / value if not value.is_absolute() else value

    @field_validator("sqlite_db_path", mode="after")
    @classmethod
    def resolve_database_path(cls, value: Path) -> Path:
        return value.resolve()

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

    @property
    def media_root(self) -> Path:
        return self.data_path or self.test_data_path


@lru_cache
def get_settings() -> Settings:
    return Settings()
