"""Database-backed atomic leader lease preventing duplicate background schedulers across instances."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import os
import socket
from typing import Any, Optional
from uuid import uuid4

from sqlalchemy import Interval, delete, func, insert, literal, or_, select, update
from sqlalchemy.exc import IntegrityError, SQLAlchemyError
from sqlalchemy.orm import Session

from app.core.config import Settings
from app.db.models import SchedulerLease


def _ensure_utc(dt: Optional[datetime]) -> Optional[datetime]:
    if dt is None:
        return None
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def _lease_time_expressions(
    db: Session,
    ttl_seconds: int = 60,
    now_override: Optional[datetime] = None,
) -> tuple[Any, Any]:
    """Use database server clock on PostgreSQL to avoid host clock skew; UTC timestamps on SQLite."""
    ttl_delta = timedelta(seconds=max(1, int(ttl_seconds)))
    is_postgres = (
        now_override is None
        and db.bind is not None
        and db.bind.dialect.name == "postgresql"
    )
    if is_postgres:
        now_expr = func.now()
        expires_expr = func.now() + literal(ttl_delta, type_=Interval())
        return now_expr, expires_expr

    now_dt = _ensure_utc(now_override) or datetime.now(timezone.utc)
    return now_dt, now_dt + ttl_delta


def resolve_holder_id(settings: Settings, component: str) -> str:
    """Return a stable unique worker/instance identifier for scheduler leases."""
    configured = settings.scheduler_leader_id.strip()
    if configured:
        return f"{configured}:{component}:{os.getpid()}"[:128]
    return f"{socket.gethostname()}:{os.getpid()}:{component}:{uuid4().hex[:6]}"[:128]


def try_acquire_or_renew_lease(
    db: Session,
    lease_name: str,
    holder_id: str,
    ttl_seconds: int = 60,
    *,
    now_override: Optional[datetime] = None,
) -> bool:
    """Atomically acquire an unheld/expired lease or renew an owned lease.

    Uses conditional SQL UPDATE and PK-enforced INSERT so two concurrent workers
    across SQLite or PostgreSQL cannot both acquire the same lease.
    """
    now, expires_at = _lease_time_expressions(db, ttl_seconds=ttl_seconds, now_override=now_override)

    try:
        # 1. Atomic conditional UPDATE: only succeeds if we already hold it OR it has expired
        update_stmt = (
            update(SchedulerLease)
            .where(
                SchedulerLease.lease_name == lease_name,
                or_(
                    SchedulerLease.holder_id == holder_id,
                    SchedulerLease.expires_at <= now,
                ),
            )
            .values(
                holder_id=holder_id,
                expires_at=expires_at,
                updated_at=now,
            )
        )
        res = db.execute(update_stmt.execution_options(synchronize_session=False))
        if (res.rowcount or 0) > 0:
            db.commit()
            db.expire_all()
            return True
        db.rollback()
    except SQLAlchemyError:
        db.rollback()
        return False

    # 2. If lease row did not exist yet, race atomically on PRIMARY KEY INSERT
    try:
        db.execute(
            insert(SchedulerLease).values(
                lease_name=lease_name,
                holder_id=holder_id,
                expires_at=expires_at,
                updated_at=now,
            )
        )
        db.commit()
        db.expire_all()
        return True
    except IntegrityError:
        db.rollback()
        # Concurrent winner inserted the row first; only acquire if it happened to be expired
        try:
            retry_stmt = (
                update(SchedulerLease)
                .where(
                    SchedulerLease.lease_name == lease_name,
                    or_(
                        SchedulerLease.holder_id == holder_id,
                        SchedulerLease.expires_at <= now,
                    ),
                )
                .values(
                    holder_id=holder_id,
                    expires_at=expires_at,
                    updated_at=now,
                )
            )
            retry_res = db.execute(retry_stmt.execution_options(synchronize_session=False))
            if (retry_res.rowcount or 0) > 0:
                db.commit()
                db.expire_all()
                return True
            db.rollback()
        except SQLAlchemyError:
            db.rollback()
        return False
    except SQLAlchemyError:
        db.rollback()
        return False


def release_lease(db: Session, lease_name: str, holder_id: str) -> bool:
    """Atomically release a lease on shutdown only when owned by holder_id."""
    try:
        res = db.execute(
            delete(SchedulerLease)
            .where(
                SchedulerLease.lease_name == lease_name,
                SchedulerLease.holder_id == holder_id,
            )
            .execution_options(synchronize_session=False)
        )
        db.commit()
        db.expire_all()
        return (res.rowcount or 0) > 0
    except SQLAlchemyError:
        db.rollback()
        return False


def verify_active_lease_owner(
    db: Session,
    lease_name: str,
    holder_id: str,
    *,
    now_override: Optional[datetime] = None,
) -> bool:
    """Verify holder_id owns an active, unexpired lease without modifying or reclaiming it."""
    now, _ = _lease_time_expressions(db, ttl_seconds=60, now_override=now_override)
    try:
        stmt = select(SchedulerLease.lease_name).where(
            SchedulerLease.lease_name == lease_name,
            SchedulerLease.holder_id == holder_id,
            SchedulerLease.expires_at > now,
        )
        return db.scalar(stmt) is not None
    except SQLAlchemyError:
        db.rollback()
        return False
