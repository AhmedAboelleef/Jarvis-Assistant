"""SQLAlchemy engine creation, schema initialization, and FastAPI DB dependency."""

from collections.abc import Generator
import logging

from fastapi import Request
from sqlalchemy import create_engine, event, text
from sqlalchemy.engine import Engine
from sqlalchemy.orm import Session, sessionmaker

from app.db.models import Base

logger = logging.getLogger("jarvis.db")


def create_db_engine(database_url: str) -> Engine:
    """Create a SQLAlchemy engine configured appropriately for SQLite or PostgreSQL."""
    is_sqlite = database_url.startswith("sqlite")
    if is_sqlite:
        engine = create_engine(
            database_url,
            connect_args={"check_same_thread": False, "timeout": 15.0},
            future=True,
        )

        @event.listens_for(engine, "connect")
        def _set_sqlite_pragmas(dbapi_connection, _connection_record) -> None:
            cursor = dbapi_connection.cursor()
            cursor.execute("PRAGMA foreign_keys=ON")
            if ":memory:" not in database_url:
                cursor.execute("PRAGMA journal_mode=WAL")
            cursor.close()
    else:
        # Neon / hosted PostgreSQL serverless pools recycle idle connections cleanly with pre_ping
        engine = create_engine(
            database_url,
            pool_pre_ping=True,
            pool_recycle=300,
            future=True,
        )

    return engine


def create_session_factory(engine: Engine) -> sessionmaker[Session]:
    """Create a configured SQLAlchemy sessionmaker bound to the provided engine."""
    return sessionmaker(autocommit=False, autoflush=False, bind=engine, future=True)


def _migrate_voice_settings_columns(engine: Engine) -> None:
    """Safely add Phase 5 Rebuild columns to existing SQLite voice_settings tables."""
    if engine.dialect.name != "sqlite":
        return
    migrations = {
        "voice_id": "ALTER TABLE voice_settings ADD COLUMN voice_id VARCHAR(128) NOT NULL DEFAULT 'bm_george'",
        "pitch_semitones": "ALTER TABLE voice_settings ADD COLUMN pitch_semitones FLOAT NOT NULL DEFAULT -0.5",
        "eq_enabled": "ALTER TABLE voice_settings ADD COLUMN eq_enabled BOOLEAN NOT NULL DEFAULT 1",
    }
    with engine.begin() as conn:
        cols = {
            row[1]
            for row in conn.execute(text("PRAGMA table_info(voice_settings)")).fetchall()
        }
        if not cols:
            return
        for col_name, ddl in migrations.items():
            if col_name not in cols:
                conn.execute(text(ddl))
                logger.info("Migrated voice_settings column: %s", col_name)


def init_db(engine: Engine) -> None:
    """Create database tables if they do not yet exist and apply additive migrations."""
    Base.metadata.create_all(bind=engine)
    _migrate_voice_settings_columns(engine)
    logger.info("Database schema initialized (%s)", engine.dialect.name)


def get_db(request: Request) -> Generator[Session, None, None]:
    """Yield a scoped SQLAlchemy session attached to the current app state."""
    session_factory: sessionmaker[Session] = request.app.state.session_factory
    db = session_factory()
    try:
        yield db
    finally:
        db.close()
