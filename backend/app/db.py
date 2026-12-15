"""Database engine and session dependency.

The schema is managed only by Alembic (`alembic upgrade head`); the app never calls
`create_all` on the real database.
"""

from collections.abc import Callable, Iterator
from functools import lru_cache
from typing import Any

from sqlalchemy import Engine, event
from sqlmodel import Session, create_engine

from app.config import get_settings


def enable_sqlite_foreign_keys(engine: Engine) -> None:
    """Turn on SQLite foreign key enforcement for every new connection."""

    @event.listens_for(engine, "connect")
    def _set_pragma(dbapi_connection: Any, _record: Any) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.close()


def make_engine(url: str, **kwargs: Any) -> Engine:
    engine = create_engine(url, connect_args={"check_same_thread": False}, **kwargs)
    enable_sqlite_foreign_keys(engine)
    return engine


@lru_cache
def get_engine() -> Engine:
    settings = get_settings()
    settings.db_path.parent.mkdir(parents=True, exist_ok=True)
    return make_engine(settings.database_url)


def get_session() -> Iterator[Session]:
    with Session(get_engine()) as session:
        yield session


SessionFactory = Callable[[], Session]


def get_session_factory() -> SessionFactory:
    """For long-lived endpoints (the event stream) that open a short session per poll."""
    return lambda: Session(get_engine())
