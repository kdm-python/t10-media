"""Reusable tags and their media associations."""

from uuid import UUID, uuid4

from sqlalchemy import CheckConstraint, Index
from sqlmodel import Field, SQLModel


class Tag(SQLModel, table=True):
    __tablename__ = "tag"
    __table_args__ = (CheckConstraint("length(normalized_name) > 0", name="nonempty_name"),)
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    name: str = Field(min_length=1, max_length=64)
    normalized_name: str = Field(min_length=1, max_length=64, unique=True)


class MediaTag(SQLModel, table=True):
    __tablename__ = "media_tag"
    __table_args__ = (Index("ix_media_tag_tag_id_media_id", "tag_id", "media_id"),)
    media_id: UUID = Field(primary_key=True, foreign_key="media.id", ondelete="CASCADE")
    tag_id: UUID = Field(primary_key=True, foreign_key="tag.id", ondelete="RESTRICT")
