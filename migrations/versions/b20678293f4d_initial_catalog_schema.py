"""Initial catalog schema

Revision ID: b20678293f4d
Revises:
"""

from typing import Sequence, Union

import sqlalchemy as sa
from alembic import op

revision: str = "b20678293f4d"
down_revision: Union[str, None] = None
branch_labels: Union[str, Sequence[str], None] = None
depends_on: Union[str, Sequence[str], None] = None


def upgrade() -> None:
    # Create tables in foreign-key dependency order.
    op.create_table(
        "author",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("discord_username", sa.String(length=100), nullable=False),
        sa.Column("discord_user_id", sa.String(length=32), nullable=True),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_author")),
        sa.UniqueConstraint("discord_user_id", name=op.f("uq_author_discord_user_id")),
    )
    op.create_table(
        "tag",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("name", sa.String(length=64), nullable=False),
        sa.Column("normalized_name", sa.String(length=64), nullable=False),
        sa.CheckConstraint("length(normalized_name) > 0", name=op.f("ck_tag_nonempty_name")),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_tag")),
        sa.UniqueConstraint("normalized_name", name=op.f("uq_tag_normalized_name")),
    )
    op.create_table(
        "media",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("sha256", sa.String(length=64), nullable=False),
        sa.Column("original_filename", sa.String(length=255), nullable=True),
        sa.Column("format", sa.String(length=32), nullable=False),
        sa.Column("mime_type", sa.String(length=100), nullable=False),
        sa.Column("file_size_bytes", sa.BigInteger(), nullable=False),
        sa.Column("width", sa.Integer(), nullable=False),
        sa.Column("height", sa.Integer(), nullable=False),
        sa.Column("is_animated", sa.Boolean(), nullable=False),
        sa.Column("frame_count", sa.Integer(), nullable=False),
        sa.Column("duration_ms", sa.Integer(), nullable=True),
        sa.Column("average_fps", sa.Float(), nullable=True),
        sa.Column("has_variable_frame_timing", sa.Boolean(), nullable=True),
        sa.Column("min_frame_duration_ms", sa.Integer(), nullable=True),
        sa.Column("max_frame_duration_ms", sa.Integer(), nullable=True),
        sa.Column("loop_mode", sa.String(length=16), nullable=False),
        sa.Column("loop_count_raw", sa.Integer(), nullable=True),
        sa.Column("has_transparency", sa.Boolean(), nullable=True),
        sa.Column("extractor_name", sa.String(length=100), nullable=False),
        sa.Column("extractor_version", sa.String(length=100), nullable=False),
        sa.Column("metadata_schema_version", sa.Integer(), nullable=False),
        sa.Column("extracted_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("author_id", sa.Uuid(), nullable=True),
        sa.Column("title", sa.String(length=255), nullable=True),
        sa.Column("description", sa.String(), nullable=True),
        sa.Column("source_url", sa.String(length=4096), nullable=True),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("updated_at", sa.DateTime(timezone=True), nullable=False),
        sa.Column("deleted_at", sa.DateTime(timezone=True), nullable=True),
        sa.CheckConstraint(
            "loop_mode IN ('once', 'finite', 'infinite', 'unknown')",
            name=op.f("ck_media_loop_mode"),
        ),
        sa.CheckConstraint(
            "average_fps IS NULL OR average_fps > 0", name=op.f("ck_media_positive_fps")
        ),
        sa.CheckConstraint(
            "duration_ms IS NULL OR duration_ms > 0", name=op.f("ck_media_positive_duration")
        ),
        sa.CheckConstraint("file_size_bytes > 0", name=op.f("ck_media_positive_size")),
        sa.CheckConstraint("frame_count > 0", name=op.f("ck_media_positive_frame_count")),
        sa.CheckConstraint("length(sha256) = 64", name=op.f("ck_media_sha256_length")),
        sa.CheckConstraint(
            "loop_count_raw IS NULL OR loop_count_raw >= 0", name=op.f("ck_media_loop_count")
        ),
        sa.CheckConstraint(
            "max_frame_duration_ms IS NULL OR max_frame_duration_ms >= 0",
            name=op.f("ck_media_max_frame_duration"),
        ),
        sa.CheckConstraint("metadata_schema_version > 0", name=op.f("ck_media_metadata_version")),
        sa.CheckConstraint(
            "min_frame_duration_ms IS NULL OR max_frame_duration_ms IS NULL OR min_frame_duration_ms <= max_frame_duration_ms",
            name=op.f("ck_media_frame_duration_order"),
        ),
        sa.CheckConstraint(
            "min_frame_duration_ms IS NULL OR min_frame_duration_ms >= 0",
            name=op.f("ck_media_min_frame_duration"),
        ),
        sa.CheckConstraint("width > 0 AND height > 0", name=op.f("ck_media_positive_dimensions")),
        sa.ForeignKeyConstraint(
            ["author_id"],
            ["author.id"],
            name=op.f("fk_media_author_id_author"),
            ondelete="RESTRICT",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media")),
        sa.UniqueConstraint("sha256", name=op.f("uq_media_sha256")),
    )
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_media_author_id"), ["author_id"], unique=False)
        batch_op.create_index(batch_op.f("ix_media_created_at"), ["created_at"], unique=False)

    op.create_table(
        "media_file",
        sa.Column("id", sa.Uuid(), nullable=False),
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("role", sa.String(length=32), nullable=False),
        sa.Column("storage_backend", sa.String(length=32), nullable=False),
        sa.Column("storage_key", sa.String(length=1024), nullable=False),
        sa.Column("created_at", sa.DateTime(timezone=True), nullable=False),
        sa.ForeignKeyConstraint(
            ["media_id"],
            ["media.id"],
            name=op.f("fk_media_file_media_id_media"),
            ondelete="CASCADE",
        ),
        sa.PrimaryKeyConstraint("id", name=op.f("pk_media_file")),
        sa.UniqueConstraint("media_id", "role", name=op.f("uq_media_file_media_id")),
        sa.UniqueConstraint(
            "storage_backend", "storage_key", name=op.f("uq_media_file_storage_backend")
        ),
    )
    with op.batch_alter_table("media_file", schema=None) as batch_op:
        batch_op.create_index(batch_op.f("ix_media_file_media_id"), ["media_id"], unique=False)

    op.create_table(
        "media_tag",
        sa.Column("media_id", sa.Uuid(), nullable=False),
        sa.Column("tag_id", sa.Uuid(), nullable=False),
        sa.ForeignKeyConstraint(
            ["media_id"], ["media.id"], name=op.f("fk_media_tag_media_id_media"), ondelete="CASCADE"
        ),
        sa.ForeignKeyConstraint(
            ["tag_id"], ["tag.id"], name=op.f("fk_media_tag_tag_id_tag"), ondelete="RESTRICT"
        ),
        sa.PrimaryKeyConstraint("media_id", "tag_id", name=op.f("pk_media_tag")),
    )
    with op.batch_alter_table("media_tag", schema=None) as batch_op:
        batch_op.create_index("ix_media_tag_tag_id_media_id", ["tag_id", "media_id"], unique=False)


def downgrade() -> None:
    # Create tables in foreign-key dependency order.
    with op.batch_alter_table("media_tag", schema=None) as batch_op:
        batch_op.drop_index("ix_media_tag_tag_id_media_id")

    op.drop_table("media_tag")
    with op.batch_alter_table("media_file", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_media_file_media_id"))

    op.drop_table("media_file")
    with op.batch_alter_table("media", schema=None) as batch_op:
        batch_op.drop_index(batch_op.f("ix_media_created_at"))
        batch_op.drop_index(batch_op.f("ix_media_author_id"))

    op.drop_table("media")
    op.drop_table("tag")
    op.drop_table("author")
