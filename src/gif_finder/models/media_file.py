"""Storage locators for media originals and derivatives."""

from datetime import datetime
from uuid import UUID, uuid4

from sqlalchemy import Column, String, UniqueConstraint
from sqlmodel import Field, SQLModel

from .types import timestamp_field


class MediaFile(SQLModel, table=True):
    __tablename__ = "media_file"
    __table_args__ = (
        UniqueConstraint("media_id", "role"),
        UniqueConstraint("storage_backend", "storage_key"),
    )
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    media_id: UUID = Field(foreign_key="media.id", ondelete="CASCADE", index=True)
    role: str = Field(default="original", max_length=32)
    storage_backend: str = Field(default="local", max_length=32)
    storage_key: str = Field(sa_column=Column(String(1024), nullable=False))
    created_at: datetime = timestamp_field()
