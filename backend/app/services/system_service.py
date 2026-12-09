"""System health diagnostics and persisted event operations."""

import json
import logging
import time
from typing import Any, Optional

from sqlalchemy import desc, select, text
from sqlalchemy.orm import Session

from app.core.exceptions import DatabaseError
from app.db.models import SystemEvent

logger = logging.getLogger("jarvis.system")


def check_database_health(db: Session) -> dict[str, Any]:
    """Execute a lightweight query to verify database availability and latency."""
    start = time.perf_counter()
    try:
        db.execute(text("SELECT 1"))
        latency_ms = round((time.perf_counter() - start) * 1000, 2)
        dialect = db.bind.dialect.name if db.bind is not None else "unknown"
        return {
            "status": "connected",
            "dialect": dialect,
            "latency_ms": latency_ms,
        }
    except Exception as exc:
        logger.exception("Database health check failed")
        raise DatabaseError("Database connectivity check failed", details=str(exc)) from exc


def record_system_event(
    db: Session,
    event_type: str,
    message: str,
    source: str = "backend",
    metadata: Optional[dict[str, Any]] = None,
) -> SystemEvent:
    """Persist a structured system event into SQLite."""
    try:
        record = SystemEvent(
            event_type=event_type,
            source=source,
            message=message,
            metadata_json=json.dumps(metadata) if metadata is not None else None,
        )
        db.add(record)
        db.commit()
        db.refresh(record)
        return record
    except Exception as exc:
        db.rollback()
        logger.exception("Failed persisting system event (%s)", event_type)
        raise DatabaseError("Failed to persist system event", details=str(exc)) from exc


def list_system_events(db: Session, limit: int = 25) -> list[SystemEvent]:
    """Fetch recent system events ordered newest-first."""
    try:
        stmt = select(SystemEvent).order_by(desc(SystemEvent.id)).limit(limit)
        return list(db.scalars(stmt).all())
    except Exception as exc:
        logger.exception("Failed querying system events")
        raise DatabaseError("Failed to query system events", details=str(exc)) from exc
