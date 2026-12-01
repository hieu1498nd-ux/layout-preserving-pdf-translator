"""Database engine, session factory, and lightweight schema migration."""

from __future__ import annotations

from sqlalchemy import create_engine, event, inspect, text
from sqlalchemy.orm import DeclarativeBase, sessionmaker

from .config import ensure_runtime_dirs, get_database_url

ensure_runtime_dirs()
DATABASE_URL = get_database_url()

_IS_SQLITE = DATABASE_URL.startswith("sqlite")
_connect_args = {"check_same_thread": False} if _IS_SQLITE else {}

engine = create_engine(DATABASE_URL, pool_pre_ping=True, connect_args=_connect_args)

if _IS_SQLITE:

    @event.listens_for(engine, "connect")
    def _set_sqlite_pragma(dbapi_connection, _connection_record) -> None:
        cursor = dbapi_connection.cursor()
        cursor.execute("PRAGMA journal_mode=WAL")
        cursor.execute("PRAGMA synchronous=NORMAL")
        cursor.execute("PRAGMA busy_timeout=5000")
        cursor.close()


SessionLocal = sessionmaker(bind=engine, expire_on_commit=False)


class Base(DeclarativeBase):
    pass


def ensure_schema() -> None:
    """Create tables and apply additive column migrations for existing local DBs."""
    from . import models  # noqa: F401

    Base.metadata.create_all(engine)
    inspector = inspect(engine)
    if "translation_jobs" not in inspector.get_table_names():
        return
    existing_cols = {col["name"] for col in inspector.get_columns("translation_jobs")}
    migrations = {
        "source_language": "ALTER TABLE translation_jobs ADD COLUMN source_language VARCHAR(64) NOT NULL DEFAULT 'auto'",
        "ocr_images": "ALTER TABLE translation_jobs ADD COLUMN ocr_images BOOLEAN NOT NULL DEFAULT 1",
        "ocr_blocks": "ALTER TABLE translation_jobs ADD COLUMN ocr_blocks INTEGER NOT NULL DEFAULT 0",
        "layout_score": "ALTER TABLE translation_jobs ADD COLUMN layout_score FLOAT",
        "warnings": "ALTER TABLE translation_jobs ADD COLUMN warnings TEXT",
    }
    with engine.begin() as conn:
        for col_name, ddl in migrations.items():
            if col_name not in existing_cols:
                conn.execute(text(ddl))
