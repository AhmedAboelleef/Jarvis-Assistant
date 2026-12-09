"""Security, local authentication, emergency STOP guard, and audit logging for PC Agent."""

from __future__ import annotations

import json
import secrets
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import PCActionLog, PCAgentState
from app.services.system_service import record_system_event

ALLOWED_LOOPBACK_HOSTS = {"127.0.0.1", "::1", "localhost", "testclient"}

SENSITIVE_ACTIONS = {
    "close_app",
    "rename_file",
    "delete_file",
    "run_approved_script",
    "run_predefined_powershell",
    "take_screenshot",
}


class PCAgentSecurity:
    """Enforces loopback-only access and local session token authentication."""

    def __init__(self, settings: Settings) -> None:
        configured = settings.pc_agent_token.strip()
        self._configured = bool(configured)
        self._token = configured or secrets.token_urlsafe(32)

    @property
    def token(self) -> str:
        """Active local PC Agent authentication token."""
        return self._token

    @property
    def is_ephemeral_token(self) -> bool:
        """True when token was auto-generated at process startup rather than fixed in .env."""
        return not self._configured

    def verify_loopback(self, client_host: Optional[str]) -> str:
        """Ensure the caller originates from localhost / loopback only."""
        normalized = (client_host or "").strip().lower()
        if normalized.startswith("::ffff:"):
            normalized = normalized[7:]
        if normalized not in ALLOWED_LOOPBACK_HOSTS:
            raise JarvisError(
                "PC Agent access is restricted to authenticated loopback connections only.",
                status_code=403,
                error_code="PC_REMOTE_ACCESS_DENIED",
                details={"client_host": client_host or "unknown"},
            )
        return normalized

    def verify_token(self, provided_token: Optional[str]) -> None:
        """Validate X-Jarvis-PC-Token using constant-time comparison."""
        candidate = (provided_token or "").strip()
        if not candidate or not secrets.compare_digest(candidate, self._token):
            raise JarvisError(
                "Invalid or missing local PC Agent authentication token.",
                status_code=401,
                error_code="PC_AUTH_REQUIRED",
            )


def get_or_init_pc_state(db: Session) -> PCAgentState:
    """Return the persisted PC Agent emergency STOP state row."""
    row = db.query(PCAgentState).filter(PCAgentState.id == 1).first()
    if row is None:
        row = PCAgentState(id=1, emergency_stopped=False, stop_reason=None)
        db.add(row)
        db.commit()
        db.refresh(row)
    return row


def ensure_not_emergency_stopped(db: Session, *, action: str, category: str, target: str, actor: str) -> None:
    """Abort execution and record an audit entry if emergency STOP is active."""
    state = get_or_init_pc_state(db)
    if state.emergency_stopped:
        record_pc_action(
            db,
            action=action,
            category=category,
            target=target,
            status="blocked_emergency_stop",
            actor=actor,
            requires_confirmation=action in SENSITIVE_ACTIONS,
            details={"reason": state.stop_reason or "Emergency STOP is active"},
        )
        raise JarvisError(
            "PC Agent is halted by Emergency STOP. Resume the agent before executing actions.",
            status_code=423,
            error_code="PC_EMERGENCY_STOPPED",
            details={"stop_reason": state.stop_reason},
        )


def record_pc_action(
    db: Session,
    *,
    action: str,
    category: str,
    target: str,
    status: str,
    actor: str = "user",
    requires_confirmation: bool = False,
    details: Optional[dict[str, Any]] = None,
) -> PCActionLog:
    """Persist an immutable PC Agent audit log record and mirror it to SystemEvent."""
    safe_details = dict(details or {})
    entry = PCActionLog(
        action=action[:64],
        category=category[:32],
        target=target[:1000],
        status=status[:24],
        actor=actor[:32],
        requires_confirmation=requires_confirmation,
        details_json=json.dumps(safe_details, ensure_ascii=False)[:4000] if safe_details else None,
        created_at=datetime.now(timezone.utc),
    )
    db.add(entry)
    db.commit()
    db.refresh(entry)

    record_system_event(
        db,
        event_type=f"pc.{action}.{status}",
        message=f"PC Agent [{actor}] {action} -> {target} ({status})",
        source="pc_agent",
        metadata={"category": category, "status": status, "requires_confirmation": requires_confirmation},
    )
    return entry
