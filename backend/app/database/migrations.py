from __future__ import annotations

from sqlalchemy import text
from sqlalchemy.engine import Engine

from app.core.logging import logger
from app.database.session import Base
from app.models import db_models  # noqa: F401


SCHEMA_VERSION = 1


def run_migrations(engine: Engine) -> None:
    """Create tables and apply incremental SQLite migrations safely."""
    Base.metadata.create_all(bind=engine)
    with engine.begin() as conn:
        conn.execute(
            text(
                "CREATE TABLE IF NOT EXISTS schema_migrations ("
                "version INTEGER PRIMARY KEY, applied_at TEXT DEFAULT CURRENT_TIMESTAMP)"
            )
        )
        row = conn.execute(text("SELECT MAX(version) FROM schema_migrations")).fetchone()
        current = row[0] if row and row[0] is not None else 0
        if current < 1:
            conn.execute(
                text("INSERT INTO schema_migrations (version) VALUES (:v)"),
                {"v": 1},
            )
            logger.info("Applied initial database schema v1")
