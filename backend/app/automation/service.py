"""Persistent APScheduler Automation Engine with SQLite sync, triggers, daily summaries, and confirmation gates."""

from __future__ import annotations

import asyncio
from datetime import datetime, timedelta, timezone
import json
import logging
from typing import TYPE_CHECKING, Any, Optional

from apscheduler.schedulers.asyncio import AsyncIOScheduler
from apscheduler.triggers.cron import CronTrigger
from apscheduler.triggers.date import DateTrigger
from apscheduler.triggers.interval import IntervalTrigger
from sqlalchemy.orm import Session, sessionmaker

from app.automation.parser import (
    ALLOWED_AUTOMATION_ACTIONS,
    SENSITIVE_AUTOMATION_ACTIONS,
    parse_natural_task,
    validate_timezone,
)
from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import (
    AutomationExecutionHistory,
    AutomationTask,
    Conversation,
    MemoryItem,
    WhatsAppContact,
)
from app.pc_agent import telemetry
from app.services.leader_lock import (
    release_lease,
    resolve_holder_id,
    try_acquire_or_renew_lease,
    verify_active_lease_owner,
)
from app.services.system_service import record_system_event
from app.whatsapp.security import ensure_utc, is_within_24h_window

if TYPE_CHECKING:
    from app.ai.service import AIService
    from app.pc_agent.service import PCAgentService
    from app.services.connection_manager import ConnectionManager
    from app.whatsapp.service import WhatsAppService

logger = logging.getLogger("jarvis.automation.engine")

VALID_KINDS = {
    "one_time_reminder",
    "recurring_reminder",
    "scheduled_task",
    "daily_summary",
    "threshold_alert",
    "pc_automation",
}
VALID_TRIGGERS = {"date", "cron", "interval", "startup", "threshold"}
VALID_OPERATORS = {"gt", "gte", "lt", "lte"}


class _AutomationLeadershipLost(Exception):
    """Internal control-flow signal raised when worker loses scheduler lease or shuts down."""


class AutomationEngineService:
    """Manages persistent APScheduler jobs, startup automations, hardware thresholds, and history."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings
        self._scheduler: Optional[AsyncIOScheduler] = None
        self._session_factory: Optional[sessionmaker] = None
        self._ai_service: Optional["AIService"] = None
        self._pc_agent_service: Optional["PCAgentService"] = None
        self._whatsapp_service: Optional["WhatsAppService"] = None
        self._ws_manager: Optional["ConnectionManager"] = None
        self._holder_id = resolve_holder_id(settings, "automation")
        self._lease_ttl_seconds: int = 60
        self._has_lease: bool = False
        self._leadership_lost: bool = False
        self._shutting_down: bool = False
        self._inflight_tasks: set[asyncio.Task[Any]] = set()

    def bind_dependencies(
        self,
        *,
        session_factory: Optional[sessionmaker] = None,
        ai_service: Optional["AIService"] = None,
        pc_agent_service: Optional["PCAgentService"] = None,
        whatsapp_service: Optional["WhatsAppService"] = None,
        ws_manager: Optional["ConnectionManager"] = None,
    ) -> None:
        if session_factory is not None:
            self._session_factory = session_factory
        if ai_service is not None:
            self._ai_service = ai_service
        if pc_agent_service is not None:
            self._pc_agent_service = pc_agent_service
        if whatsapp_service is not None:
            self._whatsapp_service = whatsapp_service
        if ws_manager is not None:
            self._ws_manager = ws_manager

    @property
    def scheduler_running(self) -> bool:
        return bool(self._scheduler and self._scheduler.running)

    async def start(
        self,
        session_factory: sessionmaker,
        *,
        lease_ttl_seconds: int = 60,
        heartbeat_interval_seconds: Optional[float] = None,
    ) -> None:
        """Start APScheduler if workers are enabled and this instance holds the DB leader lease."""
        self._session_factory = session_factory
        self._lease_ttl_seconds = max(2, int(lease_ttl_seconds))
        self._shutting_down = False
        self._leadership_lost = False
        self._has_lease = False
        if not self._settings.resolved_background_workers_enabled:
            logger.info("Automation scheduler disabled via ENABLE_BACKGROUND_WORKERS=false")
            return

        with session_factory() as db:
            if not try_acquire_or_renew_lease(
                db,
                "automation_scheduler",
                self._holder_id,
                ttl_seconds=self._lease_ttl_seconds,
            ):
                logger.info("Automation scheduler lease held by another worker; skipping duplicate start")
                return

        self._has_lease = True
        default_tz = validate_timezone(self._settings.automation_default_timezone)
        self._scheduler = AsyncIOScheduler(timezone=default_tz)
        self._scheduler.start()

        # Renew lease well before expiration regardless of threshold polling interval
        renew_sec = (
            max(0.1, float(heartbeat_interval_seconds))
            if heartbeat_interval_seconds is not None
            else max(1.0, min(20.0, self._lease_ttl_seconds / 3.0))
        )
        self._scheduler.add_job(
            self._lease_heartbeat_job,
            trigger=IntervalTrigger(seconds=renew_sec, timezone=default_tz),
            id="__jarvis_lease_heartbeat__",
            replace_existing=True,
        )

        poll_sec = max(10, int(self._settings.automation_threshold_poll_seconds))
        self._scheduler.add_job(
            self._threshold_poll_job,
            trigger=IntervalTrigger(seconds=poll_sec, timezone=default_tz),
            id="__jarvis_threshold_monitor__",
            replace_existing=True,
        )

        current = asyncio.current_task()
        if current is not None:
            self._inflight_tasks.add(current)
        try:
            with session_factory() as db:
                active_tasks = (
                    db.query(AutomationTask)
                    .filter(AutomationTask.status == "active")
                    .all()
                )
                for task in active_tasks:
                    if self._shutting_down or self._leadership_lost or not self._has_active_lease_ownership(db):
                        break
                    if self._settings.is_cloud_mode and (
                        task.kind == "pc_automation" or task.action_type.startswith("pc_")
                    ):
                        continue
                    if task.trigger_type in {"date", "cron", "interval"}:
                        self._schedule_task_in_apscheduler(db, task)
                    elif task.trigger_type == "startup":
                        await self.execute_task(
                            db,
                            task,
                            trigger_source="startup",
                            bypass_confirmation=False,
                        )
        finally:
            if current is not None:
                self._inflight_tasks.discard(current)

    async def _relinquish_leadership(self) -> None:
        """Stop scheduler and cancel other in-flight jobs without releasing another holder's lease."""
        self._leadership_lost = True
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._scheduler = None
        current = asyncio.current_task()
        for task in list(self._inflight_tasks):
            if task is not current and not task.done():
                task.cancel()

    def _has_active_lease_ownership(self, db: Session) -> bool:
        """Authoritative fencing check verifying this instance still holds an active lease."""
        if self._shutting_down or self._leadership_lost:
            return False
        if not self._has_lease:
            return True
        if self._session_factory is not None:
            with self._session_factory() as check_db:
                return verify_active_lease_owner(check_db, "automation_scheduler", self._holder_id)
        return verify_active_lease_owner(db, "automation_scheduler", self._holder_id)

    def _ensure_lease_for_side_effect(self, db: Session, trigger_source: str) -> None:
        """Abort scheduled/threshold/startup side effects immediately if lease was lost."""
        if trigger_source in {"manual", "confirmation"} or not self._has_lease:
            return
        if not self._has_active_lease_ownership(db):
            self._leadership_lost = True
            if self._scheduler is not None:
                try:
                    self._scheduler.shutdown(wait=False)
                except Exception:
                    pass
                self._scheduler = None
            current = asyncio.current_task()
            for task in list(self._inflight_tasks):
                if task is not current and not task.done():
                    task.cancel()
            raise _AutomationLeadershipLost(
                f"Worker {self._holder_id} lost automation_scheduler ownership before side effect."
            )

    async def _renew_lease_or_relinquish(self, db: Session) -> bool:
        """Renew the leader lease or stop local scheduling if leadership was lost."""
        if self._shutting_down or self._leadership_lost:
            await self._relinquish_leadership()
            return False
        renewed = try_acquire_or_renew_lease(
            db,
            "automation_scheduler",
            self._holder_id,
            ttl_seconds=self._lease_ttl_seconds,
        )
        if not renewed:
            logger.warning(
                "Worker %s lost automation_scheduler lease; relinquishing local scheduler",
                self._holder_id,
            )
            await self._relinquish_leadership()
            return False
        return True

    async def stop(self, *, shutdown_timeout_seconds: float = 5.0) -> None:
        """Shut down APScheduler cleanly, await in-flight jobs, and only then release owned lease."""
        self._shutting_down = True
        self._leadership_lost = True
        if self._scheduler is not None:
            try:
                self._scheduler.shutdown(wait=False)
            except Exception:
                pass
            self._scheduler = None

        current = asyncio.current_task()
        pending = [
            task for task in list(self._inflight_tasks)
            if task is not current and not task.done()
        ]
        for task in pending:
            task.cancel()

        if pending:
            _, still_pending = await asyncio.wait(
                pending,
                timeout=max(0.05, float(shutdown_timeout_seconds)),
            )
            still_running = list(still_pending)
        else:
            still_running = []

        if still_running:
            logger.warning(
                "Automation shutdown timed out with %d in-flight job(s) still running; keeping lease unreleased",
                len(still_running),
            )
            return

        if self._has_lease and self._session_factory is not None:
            try:
                with self._session_factory() as db:
                    release_lease(db, "automation_scheduler", self._holder_id)
            except Exception:
                pass
        self._has_lease = False

    async def parse_natural_request(
        self,
        db: Session,
        *,
        prompt: str,
        timezone_name: Optional[str] = None,
    ) -> dict[str, Any]:
        tz_str = (timezone_name or self._settings.automation_default_timezone).strip() or "UTC"
        return await parse_natural_task(
            prompt=prompt,
            timezone_name=tz_str,
            settings=self._settings,
            ai_service=self._ai_service,
            db=db,
        )

    def create_task(
        self,
        db: Session,
        *,
        title: str,
        kind: str,
        trigger_type: str,
        action_type: str = "notify",
        action_params: Optional[dict[str, Any]] = None,
        timezone_name: Optional[str] = None,
        run_at: Optional[datetime] = None,
        cron_expr: Optional[str] = None,
        interval_minutes: Optional[int] = None,
        condition_metric: Optional[str] = None,
        condition_operator: str = "gt",
        condition_threshold: Optional[float] = None,
        cooldown_minutes: int = 15,
        delivery_channel: str = "hud",
        whatsapp_number: Optional[str] = None,
        requires_confirmation: Optional[bool] = None,
        description: Optional[str] = None,
        natural_command: Optional[str] = None,
    ) -> dict[str, Any]:
        """Validate, persist to SQLite, and register a new automation task in APScheduler."""
        if kind not in VALID_KINDS:
            raise JarvisError(f"Invalid task kind '{kind}'.", status_code=400, error_code="AUTOMATION_INVALID_KIND")
        if trigger_type not in VALID_TRIGGERS:
            raise JarvisError(f"Invalid trigger type '{trigger_type}'.", status_code=400, error_code="AUTOMATION_INVALID_TRIGGER")
        if action_type not in ALLOWED_AUTOMATION_ACTIONS:
            raise JarvisError(
                f"Action '{action_type}' is not in the JARVIS automation allowlist.",
                status_code=403,
                error_code="AUTOMATION_ACTION_FORBIDDEN",
            )
        if self._settings.is_cloud_mode and (
            kind == "pc_automation" or action_type.startswith("pc_")
        ):
            raise JarvisError(
                f"PC-dependent automation '{action_type}' is disabled in cloud mode.",
                status_code=503,
                error_code="PC_AGENT_LOCAL_ONLY",
            )
        if condition_operator not in VALID_OPERATORS:
            raise JarvisError("Invalid condition operator.", status_code=400, error_code="AUTOMATION_INVALID_OPERATOR")

        tz_str = (timezone_name or self._settings.automation_default_timezone).strip() or "UTC"
        tz_info = validate_timezone(tz_str)

        parsed_run_at: Optional[datetime] = None
        if trigger_type == "date":
            if run_at is None:
                raise JarvisError("run_at timestamp is required for one-time 'date' triggers.", status_code=400, error_code="AUTOMATION_MISSING_RUN_AT")
            parsed_run_at = run_at.replace(tzinfo=tz_info) if run_at.tzinfo is None else run_at.astimezone(timezone.utc)
        elif trigger_type == "cron":
            if not cron_expr or len(cron_expr.strip().split()) != 5:
                raise JarvisError("A valid 5-field cron_expr is required for cron triggers.", status_code=400, error_code="AUTOMATION_INVALID_CRON")
            CronTrigger.from_crontab(cron_expr.strip(), timezone=tz_info)
        elif trigger_type == "interval":
            if not interval_minutes or int(interval_minutes) < 1:
                raise JarvisError("interval_minutes >= 1 is required for interval triggers.", status_code=400, error_code="AUTOMATION_INVALID_INTERVAL")
        elif trigger_type == "threshold":
            if not condition_metric or condition_threshold is None:
                raise JarvisError("condition_metric and condition_threshold are required for threshold triggers.", status_code=400, error_code="AUTOMATION_INVALID_THRESHOLD")

        enforced_confirm = bool(requires_confirmation) or (action_type in SENSITIVE_AUTOMATION_ACTIONS)
        clean_channel = delivery_channel if delivery_channel in {"hud", "whatsapp", "both"} else "hud"

        task = AutomationTask(
            title=title.strip()[:160] or "JARVIS Automation",
            description=(description or "").strip()[:2000] or None,
            natural_command=(natural_command or "").strip()[:2000] or None,
            kind=kind,
            trigger_type=trigger_type,
            timezone=tz_str,
            run_at=parsed_run_at.astimezone(timezone.utc) if parsed_run_at else None,
            cron_expr=cron_expr.strip() if cron_expr else None,
            interval_minutes=int(interval_minutes) if interval_minutes else None,
            condition_metric=condition_metric.strip() if condition_metric else None,
            condition_operator=condition_operator,
            condition_threshold=float(condition_threshold) if condition_threshold is not None else None,
            cooldown_minutes=max(1, int(cooldown_minutes)),
            action_type=action_type,
            action_params_json=json.dumps(action_params or {}, ensure_ascii=False),
            delivery_channel=clean_channel,
            whatsapp_number=(whatsapp_number or "").strip()[:32] or None,
            requires_confirmation=enforced_confirm,
            status="active",
        )
        db.add(task)
        db.commit()
        db.refresh(task)

        self._schedule_task_in_apscheduler(db, task)
        record_system_event(
            db,
            event_type="automation.task.created",
            source="automation",
            message=f"Scheduled automation '{task.title}' ({task.trigger_type} / {task.timezone})",
        )
        return self.serialize_task(task)

    def _schedule_task_in_apscheduler(self, db: Session, task: AutomationTask) -> None:
        if task.trigger_type not in {"date", "cron", "interval"}:
            return
        tz = validate_timezone(task.timezone)
        if task.trigger_type == "date" and task.run_at is not None:
            trigger = DateTrigger(run_date=ensure_utc(task.run_at), timezone=tz)
            next_fire = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
        elif task.trigger_type == "cron" and task.cron_expr:
            trigger = CronTrigger.from_crontab(task.cron_expr, timezone=tz)
            next_fire = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
        elif task.trigger_type == "interval" and task.interval_minutes:
            trigger = IntervalTrigger(minutes=task.interval_minutes, timezone=tz)
            next_fire = trigger.get_next_fire_time(None, datetime.now(timezone.utc))
        else:
            return

        task.next_run_at = next_fire
        db.commit()
        db.refresh(task)

        if self._scheduler is not None and self._scheduler.running:
            self._scheduler.add_job(
                self._scheduled_job_runner,
                trigger=trigger,
                id=task.id,
                args=[task.id],
                replace_existing=True,
                misfire_grace_time=300,
            )

    def _remove_job_from_apscheduler(self, task_id: str) -> None:
        if self._scheduler is not None:
            try:
                self._scheduler.remove_job(task_id)
            except Exception:
                pass

    async def _lease_heartbeat_job(self) -> None:
        if self._session_factory is None:
            return
        with self._session_factory() as db:
            await self._renew_lease_or_relinquish(db)

    async def _scheduled_job_runner(self, task_id: str) -> None:
        if self._session_factory is None or self._shutting_down or self._leadership_lost:
            return
        current = asyncio.current_task()
        if current is not None:
            self._inflight_tasks.add(current)
        try:
            with self._session_factory() as db:
                if not await self._renew_lease_or_relinquish(db):
                    return
                task = db.query(AutomationTask).filter(AutomationTask.id == task_id).first()
                if task is None or task.status != "active":
                    return
                await self.execute_task(db, task, trigger_source="scheduler")
        finally:
            if current is not None:
                self._inflight_tasks.discard(current)

    async def _threshold_poll_job(self) -> None:
        if self._session_factory is None or self._shutting_down or self._leadership_lost:
            return
        current = asyncio.current_task()
        if current is not None:
            self._inflight_tasks.add(current)
        try:
            with self._session_factory() as db:
                if not await self._renew_lease_or_relinquish(db):
                    return
                await self.evaluate_thresholds(db)
        finally:
            if current is not None:
                self._inflight_tasks.discard(current)

    def list_tasks(self, db: Session, status_filter: str = "all", limit: int = 80) -> list[dict[str, Any]]:
        query = db.query(AutomationTask)
        if status_filter and status_filter != "all":
            query = query.filter(AutomationTask.status == status_filter)
        rows = (
            query.order_by(AutomationTask.created_at.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return [self.serialize_task(row) for row in rows]

    def get_task(self, db: Session, task_id: str) -> AutomationTask:
        row = db.query(AutomationTask).filter(AutomationTask.id == task_id).first()
        if row is None:
            raise JarvisError("Automation task not found.", status_code=404, error_code="AUTOMATION_TASK_NOT_FOUND")
        return row

    def cancel_task(self, db: Session, task_id: str) -> dict[str, Any]:
        task = self.get_task(db, task_id)
        task.status = "cancelled"
        task.next_run_at = None
        task.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(task)
        self._remove_job_from_apscheduler(task.id)
        self._record_history(
            db,
            task=task,
            trigger_source="operator",
            status="cancelled",
            summary=f"Cancelled task '{task.title}'.",
        )
        return self.serialize_task(task)

    def pause_task(self, db: Session, task_id: str) -> dict[str, Any]:
        task = self.get_task(db, task_id)
        task.status = "paused"
        task.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(task)
        self._remove_job_from_apscheduler(task.id)
        return self.serialize_task(task)

    def resume_task(self, db: Session, task_id: str) -> dict[str, Any]:
        task = self.get_task(db, task_id)
        task.status = "active"
        task.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(task)
        self._schedule_task_in_apscheduler(db, task)
        return self.serialize_task(task)

    async def confirm_task(self, db: Session, task_id: str) -> dict[str, Any]:
        """Confirm and immediately execute a task awaiting confirmation."""
        task = self.get_task(db, task_id)
        if task.status != "awaiting_confirmation":
            raise JarvisError(
                f"Task '{task.title}' is not awaiting confirmation (status={task.status}).",
                status_code=409,
                error_code="AUTOMATION_NOT_AWAITING_CONFIRMATION",
            )
        return await self.execute_task(
            db,
            task,
            trigger_source="confirmation",
            bypass_confirmation=True,
        )

    async def execute_task(
        self,
        db: Session,
        task: AutomationTask,
        *,
        trigger_source: str = "manual",
        bypass_confirmation: bool = False,
    ) -> dict[str, Any]:
        """Execute an automation task, respecting confirmation gates, lease fencing, and history logging."""
        try:
            self._ensure_lease_for_side_effect(db, trigger_source)
        except _AutomationLeadershipLost as exc:
            logger.warning("%s", exc)
            return {"task": self.serialize_task(task), "history": None, "status": "aborted_lease_loss"}

        now = datetime.now(timezone.utc)
        params = json.loads(task.action_params_json or "{}")

        # Sensitive / destructive tasks must pause for explicit confirmation unless confirmed
        if (
            (task.requires_confirmation or task.action_type in SENSITIVE_AUTOMATION_ACTIONS)
            and not bypass_confirmation
        ):
            task.status = "awaiting_confirmation"
            task.last_status = "pending_confirmation"
            task.updated_at = now
            db.commit()
            db.refresh(task)
            summary = f"Action '{task.action_type}' requires explicit operator confirmation before execution."
            history = self._record_history(
                db,
                task=task,
                trigger_source=trigger_source,
                status="pending_confirmation",
                summary=summary,
                details={"params": params},
            )
            await self._deliver_notification(
                db,
                task=task,
                title=f"Approval Needed: {task.title}",
                body=summary,
                trigger_source=trigger_source,
            )
            return {
                "task": self.serialize_task(task),
                "history": self.serialize_history(history),
            }

        summary = ""
        details: dict[str, Any] = {}
        exec_status = "executed"
        channels: list[str] = []

        try:
            self._ensure_lease_for_side_effect(db, trigger_source)
            if task.action_type == "notify":
                msg = str(params.get("message") or task.description or task.title)
                channels = await self._deliver_notification(
                    db,
                    task=task,
                    title=task.title,
                    body=msg,
                    trigger_source=trigger_source,
                )
                summary = msg
            elif task.action_type == "daily_summary":
                summary, details = self._build_daily_summary(db)
                channels = await self._deliver_notification(
                    db,
                    task=task,
                    title=task.title,
                    body=summary,
                    trigger_source=trigger_source,
                )
            elif task.action_type == "pc_open_app":
                if self._pc_agent_service is None:
                    raise JarvisError("PC Agent service unavailable.", status_code=503, error_code="PC_UNAVAILABLE")
                details = self._pc_agent_service.open_app(db, str(params.get("app_id", "")), actor="automation")
                summary = f"Opened {details.get('label', params.get('app_id'))} (PID {details.get('pid')})."
            elif task.action_type == "pc_open_website":
                if self._pc_agent_service is None:
                    raise JarvisError("PC Agent service unavailable.", status_code=503, error_code="PC_UNAVAILABLE")
                details = self._pc_agent_service.open_website(db, str(params.get("url", "")), actor="automation")
                summary = f"Opened website {details.get('url')}."
            elif task.action_type == "pc_volume":
                if self._pc_agent_service is None:
                    raise JarvisError("PC Agent service unavailable.", status_code=503, error_code="PC_UNAVAILABLE")
                details = self._pc_agent_service.control_volume(
                    db,
                    str(params.get("action", "mute")),
                    steps=int(params.get("steps", 2)),
                    actor="automation",
                )
                summary = f"Adjusted volume ({details.get('action')})."
            elif task.action_type in {"pc_close_app", "pc_run_powershell", "pc_run_script", "pc_screenshot"}:
                if self._pc_agent_service is None:
                    raise JarvisError("PC Agent service unavailable.", status_code=503, error_code="PC_UNAVAILABLE")
                action_map = {
                    "pc_close_app": "close_app",
                    "pc_run_powershell": "run_predefined_powershell",
                    "pc_run_script": "run_approved_script",
                    "pc_screenshot": "take_screenshot",
                }
                target = str(
                    params.get("app_id")
                    or params.get("command_id")
                    or params.get("script_name")
                    or "desktop"
                )
                details = self._pc_agent_service._execute_sensitive(
                    action_map[task.action_type],
                    target,
                    params,
                )
                summary = f"Executed confirmed sensitive action {action_map[task.action_type]} on {target}."
            else:
                raise JarvisError(f"Unsupported action_type '{task.action_type}'.", status_code=400, error_code="AUTOMATION_UNSUPPORTED_ACTION")

            task.last_error = None
            if task.trigger_type == "date" or bypass_confirmation and task.trigger_type in {"date", "startup"}:
                task.status = "completed"
                task.next_run_at = None
                self._remove_job_from_apscheduler(task.id)
            elif task.trigger_type in {"cron", "interval"}:
                task.status = "active"
                if self._scheduler is not None:
                    job = self._scheduler.get_job(task.id)
                    task.next_run_at = job.next_run_time if job else task.next_run_at
            else:
                task.status = "active"

        except _AutomationLeadershipLost as exc:
            logger.warning("%s", exc)
            db.rollback()
            return {"task": self.serialize_task(task), "history": None, "status": "aborted_lease_loss"}
        except asyncio.CancelledError:
            db.rollback()
            raise
        except JarvisError as exc:
            exec_status = (
                "blocked_emergency_stop"
                if exc.error_code == "PC_EMERGENCY_STOPPED"
                else "failed"
            )
            summary = f"{exc.error_code}: {exc.message}"
            task.last_error = summary
            if task.trigger_type == "date":
                task.status = "failed"
        except Exception as exc:
            exec_status = "failed"
            summary = str(exc)
            task.last_error = summary

        task.last_run_at = now
        task.last_status = exec_status
        task.run_count = int(task.run_count or 0) + 1
        task.updated_at = now
        db.commit()
        db.refresh(task)

        history = self._record_history(
            db,
            task=task,
            trigger_source=trigger_source,
            status=exec_status,
            summary=summary,
            details=details,
            delivered_channels=",".join(channels) if channels else None,
        )
        return {
            "task": self.serialize_task(task),
            "history": self.serialize_history(history),
        }

    async def evaluate_thresholds(
        self,
        db: Session,
        telemetry_override: Optional[dict[str, Any]] = None,
    ) -> dict[str, Any]:
        """Evaluate all active hardware threshold automation rules against live or provided telemetry."""
        threshold_tasks = (
            db.query(AutomationTask)
            .filter(AutomationTask.status == "active", AutomationTask.trigger_type == "threshold")
            .all()
        )
        if not threshold_tasks:
            return {"evaluated": 0, "triggered": 0, "results": []}

        snap = telemetry_override or telemetry.collect_telemetry(include_processes=False)
        now = datetime.now(timezone.utc)
        triggered_count = 0
        results: list[dict[str, Any]] = []

        for task in threshold_tasks:
            if not self._has_active_lease_ownership(db):
                db.rollback()
                self._leadership_lost = True
                results.append({"task_id": task.id, "status": "aborted_lease_loss"})
                break

            metric_val, sensor_note = _extract_metric_value(snap, task.condition_metric or "")
            if metric_val is None:
                if not self._has_active_lease_ownership(db):
                    db.rollback()
                    self._leadership_lost = True
                    results.append({"task_id": task.id, "status": "aborted_lease_loss"})
                    break
                task.last_status = "sensor_unavailable"
                task.last_error = sensor_note
                db.commit()
                results.append({"task_id": task.id, "status": "sensor_unavailable", "note": sensor_note})
                continue

            if task.last_run_at is not None:
                elapsed = now - ensure_utc(task.last_run_at)
                if elapsed < timedelta(minutes=max(1, task.cooldown_minutes)):
                    results.append({"task_id": task.id, "status": "cooldown_active", "value": metric_val})
                    continue

            threshold = float(task.condition_threshold or 0.0)
            op = task.condition_operator
            breached = (
                (op == "gt" and metric_val > threshold)
                or (op == "gte" and metric_val >= threshold)
                or (op == "lt" and metric_val < threshold)
                or (op == "lte" and metric_val <= threshold)
            )
            if breached:
                if not self._has_active_lease_ownership(db):
                    db.rollback()
                    self._leadership_lost = True
                    results.append({"task_id": task.id, "status": "aborted_lease_loss", "value": metric_val})
                    break
                params = json.loads(task.action_params_json or "{}")
                params["message"] = (
                    f"{task.title}: observed {task.condition_metric}={metric_val} "
                    f"(threshold {op} {threshold})."
                )
                task.action_params_json = json.dumps(params)
                db.commit()
                outcome = await self.execute_task(db, task, trigger_source="threshold")
                history = outcome.get("history") if isinstance(outcome, dict) else None
                outcome_status = (
                    history.get("status")
                    if isinstance(history, dict) and history.get("status") is not None
                    else (outcome.get("status") if isinstance(outcome, dict) else None) or "unknown"
                )
                if outcome_status == "aborted_lease_loss":
                    results.append({"task_id": task.id, "status": "aborted_lease_loss", "value": metric_val})
                    break
                triggered_count += 1
                results.append({"task_id": task.id, "status": outcome_status, "value": metric_val})
            else:
                results.append({"task_id": task.id, "status": "within_threshold", "value": metric_val})

        return {"evaluated": len(threshold_tasks), "triggered": triggered_count, "results": results}

    def _build_daily_summary(self, db: Session) -> tuple[str, dict[str, Any]]:
        snap = telemetry.collect_telemetry(include_processes=False)
        cpu = snap.get("cpu", {}).get("percent", 0)
        ram = snap.get("memory", {}).get("percent", 0)
        disk = snap.get("disks", [{}])[0].get("percent", 0) if snap.get("disks") else None
        active_tasks = db.query(AutomationTask).filter(AutomationTask.status == "active").count()
        total_memories = db.query(MemoryItem).count()
        total_conversations = db.query(Conversation).count()

        summary = (
            f"JARVIS Daily Summary — Host {snap.get('hostname', 'PC')}: "
            f"CPU {cpu}%, RAM {ram}%"
            + (f", Primary Disk {disk}%." if disk is not None else ".")
            + f" Active automations: {active_tasks}. Stored memories: {total_memories}. Conversations: {total_conversations}."
        )
        details = {
            "cpu_percent": cpu,
            "ram_percent": ram,
            "disk_percent": disk,
            "active_tasks": active_tasks,
            "total_memories": total_memories,
            "total_conversations": total_conversations,
        }
        return summary, details

    async def _deliver_notification(
        self,
        db: Session,
        *,
        task: AutomationTask,
        title: str,
        body: str,
        trigger_source: str = "manual",
    ) -> list[str]:
        self._ensure_lease_for_side_effect(db, trigger_source)
        delivered: list[str] = ["hud"]
        ev = record_system_event(
            db,
            event_type="automation.notification",
            source="automation",
            message=f"{title}: {body}",
            metadata={"task_id": task.id, "kind": task.kind},
        )
        if self._ws_manager is not None:
            try:
                await self._ws_manager.broadcast_json(
                    self._ws_manager.build_event(
                        "system.event",
                        {
                            "id": ev.id,
                            "event_type": ev.event_type,
                            "source": ev.source,
                            "message": ev.message,
                            "created_at": ensure_utc(ev.created_at).isoformat(),
                        },
                    )
                )
            except Exception:
                pass

        if task.delivery_channel in {"whatsapp", "both"} and self._whatsapp_service is not None:
            target_phone = task.whatsapp_number
            if not target_phone:
                contact = (
                    db.query(WhatsAppContact)
                    .filter(WhatsAppContact.approved.is_(True), WhatsAppContact.opted_in.is_(True))
                    .first()
                )
                target_phone = contact.wa_id if contact else None

            if target_phone:
                self._ensure_lease_for_side_effect(db, trigger_source)
                try:
                    contact_row = (
                        db.query(WhatsAppContact)
                        .filter(WhatsAppContact.wa_id == target_phone)
                        .first()
                    )
                    if is_within_24h_window(contact_row):
                        await self._whatsapp_service.send_text(
                            db,
                            to_phone=target_phone,
                            body=f"[{title}] {body}",
                            message_type="scheduled_notification",
                        )
                    else:
                        await self._whatsapp_service.send_template(
                            db,
                            to_phone=target_phone,
                            template_name=self._settings.whatsapp_default_template_name,
                            language_code=self._settings.whatsapp_default_template_language,
                            body_params=[title, body],
                            message_type="scheduled_notification",
                        )
                    delivered.append("whatsapp")
                except JarvisError as exc:
                    logger.info("WhatsApp delivery skipped/failed for task %s: %s", task.id, exc.message)

        return delivered

    def list_history(self, db: Session, limit: int = 60, task_id: Optional[str] = None) -> list[dict[str, Any]]:
        query = db.query(AutomationExecutionHistory)
        if task_id:
            query = query.filter(AutomationExecutionHistory.task_id == task_id)
        rows = (
            query.order_by(AutomationExecutionHistory.id.desc())
            .limit(max(1, min(limit, 200)))
            .all()
        )
        return [self.serialize_history(row) for row in rows]

    def _record_history(
        self,
        db: Session,
        *,
        task: AutomationTask,
        trigger_source: str,
        status: str,
        summary: str,
        details: Optional[dict[str, Any]] = None,
        delivered_channels: Optional[str] = None,
    ) -> AutomationExecutionHistory:
        entry = AutomationExecutionHistory(
            task_id=task.id,
            task_title=task.title,
            trigger_source=trigger_source,
            status=status,
            summary=summary[:2000],
            details_json=json.dumps(details, ensure_ascii=False)[:4000] if details else None,
            delivered_channels=delivered_channels,
            executed_at=datetime.now(timezone.utc),
        )
        db.add(entry)
        db.commit()
        db.refresh(entry)
        return entry

    @staticmethod
    def serialize_task(item: AutomationTask) -> dict[str, Any]:
        return {
            "id": item.id,
            "title": item.title,
            "description": item.description,
            "natural_command": item.natural_command,
            "kind": item.kind,
            "trigger_type": item.trigger_type,
            "timezone": item.timezone,
            "run_at": ensure_utc(item.run_at).isoformat() if item.run_at else None,
            "cron_expr": item.cron_expr,
            "interval_minutes": item.interval_minutes,
            "condition_metric": item.condition_metric,
            "condition_operator": item.condition_operator,
            "condition_threshold": item.condition_threshold,
            "cooldown_minutes": item.cooldown_minutes,
            "action_type": item.action_type,
            "action_params": json.loads(item.action_params_json or "{}"),
            "delivery_channel": item.delivery_channel,
            "whatsapp_number": item.whatsapp_number,
            "requires_confirmation": bool(item.requires_confirmation),
            "status": item.status,
            "next_run_at": ensure_utc(item.next_run_at).isoformat() if item.next_run_at else None,
            "last_run_at": ensure_utc(item.last_run_at).isoformat() if item.last_run_at else None,
            "last_status": item.last_status,
            "last_error": item.last_error,
            "run_count": int(item.run_count or 0),
            "created_at": ensure_utc(item.created_at).isoformat(),
            "updated_at": ensure_utc(item.updated_at).isoformat(),
        }

    @staticmethod
    def serialize_history(item: AutomationExecutionHistory) -> dict[str, Any]:
        return {
            "id": item.id,
            "task_id": item.task_id,
            "task_title": item.task_title,
            "trigger_source": item.trigger_source,
            "status": item.status,
            "summary": item.summary,
            "details": json.loads(item.details_json) if item.details_json else None,
            "delivered_channels": item.delivered_channels,
            "executed_at": ensure_utc(item.executed_at).isoformat(),
        }


def _extract_metric_value(snap: dict[str, Any], metric: str) -> tuple[Optional[float], Optional[str]]:
    if metric == "cpu_percent":
        val = snap.get("cpu", {}).get("percent")
        return (float(val), None) if val is not None else (None, "CPU usage unavailable.")
    if metric == "ram_percent":
        val = snap.get("memory", {}).get("percent")
        return (float(val), None) if val is not None else (None, "RAM usage unavailable.")
    if metric == "disk_percent":
        disks = snap.get("disks") or []
        val = disks[0].get("percent") if disks else None
        return (float(val), None) if val is not None else (None, "Disk telemetry unavailable.")
    if metric == "gpu_temperature_c":
        val = snap.get("gpu", {}).get("temperature_c")
        return (float(val), None) if val is not None else (None, "GPU temperature sensor unavailable.")
    if metric == "cpu_temperature_c":
        sensors = snap.get("temperatures", {}).get("sensors") or []
        cpu_sensors = [
            s
            for s in sensors
            if s.get("sensor") != "nvidia-smi"
            and any(k in str(s.get("label", "")).lower() or k in str(s.get("sensor", "")).lower() for k in ("cpu", "core", "package", "acpi", "tctl", "k10temp"))
        ]
        if cpu_sensors and cpu_sensors[0].get("current_c") is not None:
            return float(cpu_sensors[0]["current_c"]), None
        return None, "CPU thermal sensor not exposed by Windows/drivers on this host."
    return None, f"Unsupported threshold metric '{metric}'."
