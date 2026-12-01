"""Engine creation and request-scoped sessions. Alembic owns schema creation."""

from collections.abc import Iterator

from fastapi import Request
from sqlalchemy import Engine, event
from sqlmodel import Session, create_engine

from gif_finder.config import Settings


def create_db_engine(settings: Settings) -> Engine:
    settings.sqlite_db_path.parent.mkdir(parents=True, exist_ok=True)
    engine = create_engine(
        settings.database_url,
        connect_args={
            "check_same_thread": False,
            "timeout": 5,
            "autocommit": False,
        },
    )

    @event.listens_for(engine, "connect")
    def configure_sqlite(connection, _record) -> None:
        # PRAGMAs must run outside a transaction (Python 3.13 sqlite3).
        previous = connection.autocommit
        connection.autocommit = True
        try:
            cursor = connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            cursor.execute("PRAGMA busy_timeout=5000")
            cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
        finally:
            connection.autocommit = previous

    return engine


def get_session(request: Request) -> Iterator[Session]:
    with Session(request.app.state.engine) as session:
        yield session
