"""Central orchestration service for the Windows PC Agent."""

from __future__ import annotations

import json
import subprocess
from datetime import datetime, timezone
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import PCActionLog, PCPendingConfirmation
from app.pc_agent import apps, automation, files, telemetry
from app.pc_agent.security import (
    PCAgentSecurity,
    ensure_not_emergency_stopped,
    get_or_init_pc_state,
    record_pc_action,
)


class PCAgentService:
    """Executes allowlisted Windows PC actions with confirmation gates, emergency STOP, and audit logging."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self.security = PCAgentSecurity(settings)
        self._active_procs: set[subprocess.Popen[str]] = set()

    @property
    def settings(self) -> Settings:
        return self._settings

    def assert_local_pc_available(self, action: str = "pc_control") -> None:
        """Block Windows PC control actions when running in cloud deployment mode."""
        if self._settings.is_cloud_mode:
            raise JarvisError(
                f"PC Agent action '{action}' is unavailable in cloud mode; run JARVIS locally on Windows.",
                status_code=503,
                error_code="PC_AGENT_LOCAL_ONLY",
            )

    def get_or_init_state(self, db: Session):
        return get_or_init_pc_state(db)

    def get_status(self, db: Session) -> dict[str, Any]:
        """Return full PC Agent readiness, allowlists, emergency state, and queue counts."""
        state = get_or_init_pc_state(db)
        pending_count = (
            db.query(PCPendingConfirmation)
            .filter(PCPendingConfirmation.status == "pending")
            .count()
        )
        total_logs = db.query(PCActionLog).count()
        if self._settings.is_cloud_mode:
            return {
                "emergency_stopped": bool(state.emergency_stopped),
                "stop_reason": state.stop_reason,
                "updated_at": state.updated_at.isoformat(),
                "cloud_mode": True,
                "pc_control_available": False,
                "token_ephemeral": False,
                "allowed_apps": [],
                "configured_games": [],
                "allowed_domains": [],
                "allowed_dirs": [],
                "predefined_powershell": [],
                "approved_scripts": [],
                "pending_confirmations_count": pending_count,
                "total_logs_count": total_logs,
            }
        return {
            "emergency_stopped": bool(state.emergency_stopped),
            "stop_reason": state.stop_reason,
            "updated_at": state.updated_at.isoformat(),
            "cloud_mode": self._settings.is_cloud_mode,
            "pc_control_available": not self._settings.is_cloud_mode,
            "token_ephemeral": self.security.is_ephemeral_token,
            "allowed_apps": apps.list_allowed_apps(),
            "configured_games": list(apps.parse_configured_games(self._settings).values()),
            "allowed_domains": [
                d.strip().lower() for d in self._settings.pc_allowed_domains.split(",") if d.strip()
            ],
            "allowed_dirs": [str(path) for path in files.get_allowed_roots(self._settings)],
            "predefined_powershell": automation.list_predefined_powershell(),
            "approved_scripts": automation.list_approved_scripts(self._settings),
            "pending_confirmations_count": pending_count,
            "total_logs_count": total_logs,
        }

    def emergency_stop(self, db: Session, reason: str = "User triggered Emergency STOP", actor: str = "user") -> dict[str, Any]:
        """Immediately halt all PC Agent execution and terminate active automation subprocesses."""
        self.assert_local_pc_available("emergency_stop")
        state = get_or_init_pc_state(db)
        state.emergency_stopped = True
        state.stop_reason = reason.strip() or "Emergency STOP triggered"
        state.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(state)

        killed_pids: list[int] = []
        for proc in list(self._active_procs):
            try:
                proc.terminate()
                killed_pids.append(proc.pid)
            except Exception:
                pass
            finally:
                self._active_procs.discard(proc)

        record_pc_action(
            db,
            action="emergency_stop",
            category="security",
            target="pc_agent",
            status="executed",
            actor=actor,
            requires_confirmation=False,
            details={"reason": state.stop_reason, "terminated_pids": killed_pids},
        )
        return {
            "emergency_stopped": True,
            "stop_reason": state.stop_reason,
            "terminated_pids": killed_pids,
        }

    def emergency_resume(self, db: Session, actor: str = "user") -> dict[str, Any]:
        """Clear Emergency STOP and re-enable allowlisted PC Agent operations."""
        self.assert_local_pc_available("emergency_resume")
        state = get_or_init_pc_state(db)
        state.emergency_stopped = False
        state.stop_reason = None
        state.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(state)

        record_pc_action(
            db,
            action="emergency_resume",
            category="security",
            target="pc_agent",
            status="executed",
            actor=actor,
            requires_confirmation=False,
        )
        return {"emergency_stopped": False, "stop_reason": None}

    def get_telemetry(self, db: Session, *, include_processes: bool = True, process_limit: int = 12) -> dict[str, Any]:
        """Read real-time hardware telemetry via psutil and nvidia-smi."""
        self.assert_local_pc_available("get_telemetry")
        data = telemetry.collect_telemetry(include_processes=include_processes, process_limit=process_limit)
        data["emergency_stopped"] = bool(get_or_init_pc_state(db).emergency_stopped)
        return data

    def list_processes(self, limit: int = 15, sort_by: str = "cpu") -> list[dict[str, Any]]:
        self.assert_local_pc_available("list_processes")
        return telemetry.list_processes(limit=limit, sort_by=sort_by)

    def _run_logged(
        self,
        db: Session,
        *,
        action: str,
        category: str,
        target: str,
        actor: str,
        fn: Any,
        requires_confirmation: bool = False,
    ) -> dict[str, Any]:
        self.assert_local_pc_available(action)
        ensure_not_emergency_stopped(db, action=action, category=category, target=target, actor=actor)
        try:
            result = fn()
        except JarvisError as exc:
            record_pc_action(
                db,
                action=action,
                category=category,
                target=target,
                status="blocked",
                actor=actor,
                requires_confirmation=requires_confirmation,
                details={"error_code": exc.error_code, "message": exc.message},
            )
            raise
        record_pc_action(
            db,
            action=action,
            category=category,
            target=target,
            status="executed",
            actor=actor,
            requires_confirmation=requires_confirmation,
            details=result if isinstance(result, dict) else {"result": result},
        )
        return result

    # --- Safe / Immediate Allowlisted Actions ---

    def open_app(self, db: Session, app_id: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="open_app",
            category="apps",
            target=app_id,
            actor=actor,
            fn=lambda: apps.open_app(app_id),
        )

    def open_website(self, db: Session, url: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="open_website",
            category="apps",
            target=url,
            actor=actor,
            fn=lambda: apps.open_website(url, self._settings.pc_allowed_domains),
        )

    def launch_game(self, db: Session, game_id: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="launch_game",
            category="apps",
            target=game_id,
            actor=actor,
            fn=lambda: apps.launch_configured_game(game_id, self._settings),
        )

    def list_windows(self) -> list[dict[str, Any]]:
        self.assert_local_pc_available("list_windows")
        return apps.list_open_windows()

    def switch_window(self, db: Session, target: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="switch_window",
            category="apps",
            target=target,
            actor=actor,
            fn=lambda: apps.switch_window(target),
        )

    def search_files(
        self,
        db: Session,
        query: str,
        *,
        kind: str = "all",
        directory: Optional[str] = None,
        limit: int = 30,
        actor: str = "user",
    ) -> dict[str, Any]:
        items = self._run_logged(
            db,
            action="search_files",
            category="files",
            target=query,
            actor=actor,
            fn=lambda: {"items": files.search_paths(query, self._settings, kind=kind, directory=directory, limit=limit)},
        )
        return items

    def create_folder(self, db: Session, path: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="create_folder",
            category="files",
            target=path,
            actor=actor,
            fn=lambda: files.create_folder(path, self._settings),
        )

    def read_document(self, db: Session, path: str, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="read_document",
            category="files",
            target=path,
            actor=actor,
            fn=lambda: files.read_document(path, self._settings),
        )

    def control_volume(self, db: Session, action: str, steps: int = 2, actor: str = "user") -> dict[str, Any]:
        return self._run_logged(
            db,
            action="control_volume",
            category="automation",
            target=f"{action}:{steps}",
            actor=actor,
            fn=lambda: automation.control_volume(action, steps=steps),
        )

    # --- Sensitive Actions (Confirmation Gated) ---

    def _validate_sensitive_request(self, action: str, target: str, params: dict[str, Any]) -> None:
        """Fail fast on invalid or disallowed requests before queueing a confirmation."""
        if action == "close_app":
            normalized = target.strip().lower()
            if normalized not in apps.SAFE_APP_ALLOWLIST or normalized == "explorer":
                apps.close_app(target)  # raises appropriate JarvisError
        elif action == "rename_file":
            new_name = str(params.get("new_name") or "").strip()
            if not new_name or "/" in new_name or "\\" in new_name or ".." in new_name:
                raise JarvisError("Invalid new filename.", status_code=400, error_code="PC_INVALID_FILENAME")
            files._assert_not_sensitive_file(files._resolve_sandboxed_path(target, self._settings))
        elif action == "delete_file":
            resolved = files._resolve_sandboxed_path(target, self._settings)
            files._assert_not_sensitive_file(resolved)
            if not resolved.exists() or not resolved.is_file():
                raise JarvisError(
                    "Only existing regular files inside allowed directories can be queued for deletion.",
                    status_code=400,
                    error_code="PC_INVALID_DELETE_TARGET",
                )
        elif action == "run_predefined_powershell":
            if target.strip().lower() not in automation.PREDEFINED_POWERSHELL_COMMANDS:
                raise JarvisError(
                    f"Predefined PowerShell command '{target}' is not allowlisted.",
                    status_code=403,
                    error_code="PC_POWERSHELL_NOT_ALLOWED",
                )
        elif action == "run_approved_script":
            available = {item["name"] for item in automation.list_approved_scripts(self._settings)}
            if target.strip() not in available:
                raise JarvisError(
                    f"Script '{target}' is not in the approved scripts directory.",
                    status_code=403,
                    error_code="PC_SCRIPT_NOT_APPROVED",
                )

    def _execute_sensitive(self, action: str, target: str, params: dict[str, Any]) -> dict[str, Any]:
        self.assert_local_pc_available(action)
        if action == "close_app":
            return apps.close_app(target)
        if action == "rename_file":
            return files.rename_file(target, str(params["new_name"]), self._settings)
        if action == "delete_file":
            return files.delete_file(target, self._settings)
        if action == "run_predefined_powershell":
            return automation.run_predefined_powershell(target, self._active_procs)
        if action == "run_approved_script":
            return automation.run_approved_script(target, self._settings, self._active_procs)
        if action == "take_screenshot":
            return automation.take_screenshot(self._settings)
        raise JarvisError(f"Unknown sensitive action '{action}'.", status_code=400, error_code="PC_UNKNOWN_ACTION")

    def request_sensitive_action(
        self,
        db: Session,
        *,
        action: str,
        category: str,
        target: str,
        summary: str,
        params: Optional[dict[str, Any]] = None,
        actor: str = "user",
    ) -> dict[str, Any]:
        """Queue a sensitive action for explicit user approval (never executes implicitly)."""
        self.assert_local_pc_available(action)
        ensure_not_emergency_stopped(db, action=action, category=category, target=target, actor=actor)
        clean_params = dict(params or {})
        try:
            self._validate_sensitive_request(action, target, clean_params)
        except JarvisError as exc:
            record_pc_action(
                db,
                action=action,
                category=category,
                target=target,
                status="blocked",
                actor=actor,
                requires_confirmation=True,
                details={"error_code": exc.error_code, "message": exc.message},
            )
            raise

        pending = PCPendingConfirmation(
            action=action,
            category=category,
            target=target,
            params_json=json.dumps(clean_params, ensure_ascii=False),
            summary=summary,
            status="pending",
        )
        db.add(pending)
        db.commit()
        db.refresh(pending)

        record_pc_action(
            db,
            action=action,
            category=category,
            target=target,
            status="pending_confirmation",
            actor=actor,
            requires_confirmation=True,
            details={"confirmation_id": pending.id, "summary": summary},
        )
        return {
            "status": "pending_confirmation",
            "confirmation": self.serialize_confirmation(pending),
        }

    def list_confirmations(self, db: Session, status_filter: str = "pending", limit: int = 30) -> list[dict[str, Any]]:
        self.assert_local_pc_available("list_confirmations")
        query = db.query(PCPendingConfirmation)
        if status_filter and status_filter != "all":
            query = query.filter(PCPendingConfirmation.status == status_filter)
        rows = query.order_by(PCPendingConfirmation.created_at.desc()).limit(max(1, min(limit, 100))).all()
        return [self.serialize_confirmation(row) for row in rows]

    def approve_confirmation(self, db: Session, confirmation_id: str, actor: str = "user") -> dict[str, Any]:
        self.assert_local_pc_available("approve_confirmation")
        pending = db.query(PCPendingConfirmation).filter(PCPendingConfirmation.id == confirmation_id).first()
        if pending is None:
            raise JarvisError("Confirmation request not found.", status_code=404, error_code="PC_CONFIRMATION_NOT_FOUND")
        if pending.status != "pending":
            raise JarvisError(
                f"Confirmation request is already '{pending.status}'.",
                status_code=409,
                error_code="PC_CONFIRMATION_RESOLVED",
            )

        ensure_not_emergency_stopped(
            db,
            action=pending.action,
            category=pending.category,
            target=pending.target,
            actor=actor,
        )

        params = json.loads(pending.params_json or "{}")
        result = self._execute_sensitive(pending.action, pending.target, params)
        pending.status = "approved"
        pending.resolved_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(pending)

        record_pc_action(
            db,
            action=pending.action,
            category=pending.category,
            target=pending.target,
            status="executed",
            actor=actor,
            requires_confirmation=True,
            details={"confirmation_id": pending.id, "result": result},
        )
        return {
            "status": "executed",
            "confirmation": self.serialize_confirmation(pending),
            "result": result,
        }

    def reject_confirmation(self, db: Session, confirmation_id: str, actor: str = "user") -> dict[str, Any]:
        self.assert_local_pc_available("reject_confirmation")
        pending = db.query(PCPendingConfirmation).filter(PCPendingConfirmation.id == confirmation_id).first()
        if pending is None:
            raise JarvisError("Confirmation request not found.", status_code=404, error_code="PC_CONFIRMATION_NOT_FOUND")
        if pending.status != "pending":
            raise JarvisError(
                f"Confirmation request is already '{pending.status}'.",
                status_code=409,
                error_code="PC_CONFIRMATION_RESOLVED",
            )

        pending.status = "rejected"
        pending.resolved_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(pending)

        record_pc_action(
            db,
            action=pending.action,
            category=pending.category,
            target=pending.target,
            status="rejected",
            actor=actor,
            requires_confirmation=True,
            details={"confirmation_id": pending.id},
        )
        return {
            "status": "rejected",
            "confirmation": self.serialize_confirmation(pending),
        }

    def list_logs(self, db: Session, limit: int = 50) -> list[dict[str, Any]]:
        self.assert_local_pc_available("list_logs")
        rows = (
            db.query(PCActionLog)
            .order_by(PCActionLog.id.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return [
            {
                "id": row.id,
                "action": row.action,
                "category": row.category,
                "target": row.target,
                "status": row.status,
                "actor": row.actor,
                "requires_confirmation": row.requires_confirmation,
                "details": json.loads(row.details_json) if row.details_json else None,
                "created_at": row.created_at.isoformat(),
            }
            for row in rows
        ]

    @staticmethod
    def serialize_confirmation(item: PCPendingConfirmation) -> dict[str, Any]:
        return {
            "id": item.id,
            "action": item.action,
            "category": item.category,
            "target": item.target,
            "params": json.loads(item.params_json or "{}"),
            "summary": item.summary,
            "status": item.status,
            "created_at": item.created_at.isoformat(),
            "resolved_at": item.resolved_at.isoformat() if item.resolved_at else None,
        }
