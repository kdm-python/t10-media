"""Preserve the uploaded name and add an editable catalog filename."""

import sqlalchemy as sa
from alembic import op

revision = "24aab5d6743f"
down_revision = "b20678293f4d"
branch_labels = None
depends_on = None


def upgrade() -> None:
    op.add_column("media", sa.Column("filename", sa.String(length=255), nullable=True))
    op.execute("UPDATE media SET filename = original_filename")


def downgrade() -> None:
    op.drop_column("media", "filename")
