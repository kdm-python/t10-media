"""Migration configuration uses the same local settings as the application."""

from alembic import context
from sqlmodel import SQLModel

from gif_finder import models  # noqa: F401 -- register model metadata
from gif_finder.config import get_settings
from gif_finder.db import create_db_engine
from gif_finder.logging import configure_logging, get_logger

settings = get_settings()
configure_logging(settings.log_level)
target_metadata = SQLModel.metadata


def run_migrations_offline():
    context.configure(
        url=settings.database_url,
        target_metadata=target_metadata,
        literal_binds=True,
        dialect_opts={"paramstyle": "named"},
        render_as_batch=True,
        compare_type=True,
    )
    with context.begin_transaction():
        context.run_migrations()


def run_migrations_online():
    engine = create_db_engine(settings)
    try:
        with engine.connect() as connection:
            context.configure(
                connection=connection,
                target_metadata=target_metadata,
                render_as_batch=True,
                compare_type=True,
            )
            with context.begin_transaction():
                context.run_migrations()
        get_logger("migrations").info("Migration operation completed")
    finally:
        engine.dispose()


if context.is_offline_mode():
    run_migrations_offline()
else:
    run_migrations_online()
