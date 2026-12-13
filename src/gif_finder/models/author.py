"""Author attribution model."""

from uuid import UUID, uuid4

from sqlmodel import Field, SQLModel


class Author(SQLModel, table=True):
    __tablename__ = "author"
    id: UUID = Field(default_factory=uuid4, primary_key=True)
    discord_username: str = Field(min_length=1, max_length=100)
    discord_user_id: str | None = Field(default=None, max_length=32, unique=True)
