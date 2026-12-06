from typing import Any, Dict

from sqlalchemy import create_engine, event
from sqlalchemy.engine import Engine
from sqlalchemy.pool import NullPool


def normalize_database_url(database_url: str) -> str:
    """Normalize postgres:// and bare postgresql:// URLs to use psycopg v3."""
    url = database_url.strip()
    if url.startswith("postgres://"):
        return "postgresql+psycopg://" + url[len("postgres://") :]
    if url.startswith("postgresql://"):
        return "postgresql+psycopg://" + url[len("postgresql://") :]
    return url


def _configure_sqlite_pragmas(engine: Engine) -> None:
    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record):
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA foreign_keys=ON")
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.close()


def build_engine(database_url: str, *, use_null_pool: bool = False) -> Engine:
    """Create a configured SQLAlchemy Engine for SQLite or PostgreSQL/Neon."""
    normalized_url = normalize_database_url(database_url)
    if normalized_url.startswith("sqlite"):
        sqlite_kwargs: Dict[str, Any] = {
            "connect_args": {"check_same_thread": False},
            "pool_pre_ping": True,
        }
        if use_null_pool:
            sqlite_kwargs["poolclass"] = NullPool
        engine = create_engine(normalized_url, **sqlite_kwargs)
        _configure_sqlite_pragmas(engine)
        return engine

    pg_kwargs: Dict[str, Any] = {"pool_pre_ping": True}
    if use_null_pool:
        pg_kwargs["poolclass"] = NullPool
    else:
        pg_kwargs.update({"pool_size": 5, "max_overflow": 10, "pool_recycle": 300})
    return create_engine(normalized_url, **pg_kwargs)
