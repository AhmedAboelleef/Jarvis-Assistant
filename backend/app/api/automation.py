"""REST API endpoints for the Phase 10 Persistent Automation Engine (APScheduler)."""

from __future__ import annotations

from datetime import datetime, timezone
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.automation.service import AutomationEngineService
from app.core.exceptions import JarvisError
from app.db.session import get_db

router = APIRouter(prefix="/automation", tags=["automation-engine"])


def get_automation_service(request: Request) -> AutomationEngineService:
    return request.app.state.automation_service


class NaturalParseRequest(BaseModel):
    prompt: str = Field(min_length=1, max_length=1000)
    timezone: Optional[str] = Field(default=None, max_length=64)
    auto_create: bool = False
    delivery_channel: Optional[str] = Field(default=None, pattern="^(hud|whatsapp|both)$")
    whatsapp_number: Optional[str] = Field(default=None, max_length=32)


class CreateAutomationTaskRequest(BaseModel):
    title: str = Field(min_length=1, max_length=160)
    kind: str = Field(
        default="one_time_reminder",
        pattern="^(one_time_reminder|recurring_reminder|scheduled_task|daily_summary|threshold_alert|pc_automation)$",
    )
    trigger_type: str = Field(
        default="date",
        pattern="^(date|cron|interval|startup|threshold)$",
    )
    timezone: Optional[str] = Field(default=None, max_length=64)
    run_at_iso: Optional[str] = Field(default=None, max_length=64)
    cron_expr: Optional[str] = Field(default=None, max_length=64)
    interval_minutes: Optional[int] = Field(default=None, ge=1, le=43200)
    condition_metric: Optional[str] = Field(default=None, max_length=48)
    condition_operator: str = Field(default="gt", pattern="^(gt|gte|lt|lte)$")
    condition_threshold: Optional[float] = None
    cooldown_minutes: int = Field(default=15, ge=1, le=1440)
    action_type: str = Field(default="notify", max_length=48)
    action_params: dict[str, Any] = Field(default_factory=dict)
    delivery_channel: str = Field(default="hud", pattern="^(hud|whatsapp|both)$")
    whatsapp_number: Optional[str] = Field(default=None, max_length=32)
    requires_confirmation: Optional[bool] = None
    description: Optional[str] = Field(default=None, max_length=2000)
    natural_command: Optional[str] = Field(default=None, max_length=2000)


class ThresholdCheckRequest(BaseModel):
    telemetry_override: Optional[dict[str, Any]] = None


@router.get("/status")
def get_automation_status(
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    tasks = service.list_tasks(db, limit=200)
    return {
        "scheduler_running": service.scheduler_running,
        "default_timezone": service._settings.automation_default_timezone,
        "default_cpu_temp_threshold": service._settings.automation_default_cpu_temp_threshold,
        "threshold_poll_seconds": service._settings.automation_threshold_poll_seconds,
        "active_count": sum(1 for t in tasks if t["status"] == "active"),
        "awaiting_confirmation_count": sum(
            1 for t in tasks if t["status"] == "awaiting_confirmation"
        ),
        "total_tasks": len(tasks),
    }


@router.post("/parse")
async def parse_natural_automation(
    payload: NaturalParseRequest,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    """Convert natural language into a structured automation task spec, optionally persisting it."""
    spec = await service.parse_natural_request(
        db,
        prompt=payload.prompt,
        timezone_name=payload.timezone,
    )
    if payload.delivery_channel:
        spec["delivery_channel"] = payload.delivery_channel

    if payload.auto_create:
        run_at_dt: Optional[datetime] = None
        if spec.get("run_at"):
            run_at_dt = datetime.fromisoformat(str(spec["run_at"]).replace("Z", "+00:00"))
        created = service.create_task(
            db,
            title=str(spec.get("title") or payload.prompt[:80]),
            kind=str(spec.get("kind") or "one_time_reminder"),
            trigger_type=str(spec.get("trigger_type") or "date"),
            action_type=str(spec.get("action_type") or "notify"),
            action_params=spec.get("action_params") or {},
            timezone_name=str(spec.get("timezone") or payload.timezone or ""),
            run_at=run_at_dt,
            cron_expr=spec.get("cron_expr"),
            interval_minutes=spec.get("interval_minutes"),
            condition_metric=spec.get("condition_metric"),
            condition_operator=str(spec.get("condition_operator") or "gt"),
            condition_threshold=spec.get("condition_threshold"),
            cooldown_minutes=int(spec.get("cooldown_minutes") or 15),
            delivery_channel=str(spec.get("delivery_channel") or "hud"),
            whatsapp_number=payload.whatsapp_number,
            requires_confirmation=spec.get("requires_confirmation"),
            description=spec.get("description"),
            natural_command=payload.prompt,
        )
        return {"parsed": spec, "created_task": created}

    return {"parsed": spec, "created_task": None}


@router.get("/tasks")
def list_automation_tasks(
    status: str = Query(default="all"),
    limit: int = Query(default=80, ge=1, le=200),
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return {"tasks": service.list_tasks(db, status_filter=status, limit=limit)}


@router.post("/tasks")
def create_automation_task(
    payload: CreateAutomationTaskRequest,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    run_at_dt: Optional[datetime] = None
    if payload.run_at_iso:
        try:
            run_at_dt = datetime.fromisoformat(payload.run_at_iso.replace("Z", "+00:00"))
        except ValueError as exc:
            raise JarvisError(
                "Invalid run_at_iso format; expected ISO-8601 timestamp.",
                status_code=400,
                error_code="AUTOMATION_INVALID_TIMESTAMP",
            ) from exc

    task = service.create_task(
        db,
        title=payload.title,
        kind=payload.kind,
        trigger_type=payload.trigger_type,
        action_type=payload.action_type,
        action_params=payload.action_params,
        timezone_name=payload.timezone,
        run_at=run_at_dt,
        cron_expr=payload.cron_expr,
        interval_minutes=payload.interval_minutes,
        condition_metric=payload.condition_metric,
        condition_operator=payload.condition_operator,
        condition_threshold=payload.condition_threshold,
        cooldown_minutes=payload.cooldown_minutes,
        delivery_channel=payload.delivery_channel,
        whatsapp_number=payload.whatsapp_number,
        requires_confirmation=payload.requires_confirmation,
        description=payload.description,
        natural_command=payload.natural_command,
    )
    return {"task": task}


@router.post("/tasks/{task_id}/run")
async def run_automation_task_now(
    task_id: str,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    task = service.get_task(db, task_id)
    return await service.execute_task(db, task, trigger_source="manual")


@router.post("/tasks/{task_id}/confirm")
async def confirm_automation_task(
    task_id: str,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return await service.confirm_task(db, task_id)


@router.post("/tasks/{task_id}/pause")
def pause_automation_task(
    task_id: str,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return {"task": service.pause_task(db, task_id)}


@router.post("/tasks/{task_id}/resume")
def resume_automation_task(
    task_id: str,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return {"task": service.resume_task(db, task_id)}


@router.delete("/tasks/{task_id}")
def cancel_automation_task(
    task_id: str,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return {"task": service.cancel_task(db, task_id)}


@router.post("/thresholds/evaluate")
async def evaluate_automation_thresholds(
    payload: Optional[ThresholdCheckRequest] = None,
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return await service.evaluate_thresholds(
        db,
        telemetry_override=payload.telemetry_override if payload else None,
    )


@router.get("/history")
def list_automation_history(
    limit: int = Query(default=60, ge=1, le=200),
    task_id: Optional[str] = Query(default=None),
    db: Session = Depends(get_db),
    service: AutomationEngineService = Depends(get_automation_service),
) -> dict:
    return {"history": service.list_history(db, limit=limit, task_id=task_id)}
