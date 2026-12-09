"""Natural-language and AI-assisted parser converting user instructions into structured automation specs."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import json
import re
from typing import TYPE_CHECKING, Any, Optional
from zoneinfo import ZoneInfo, ZoneInfoNotFoundError

from sqlalchemy.orm import Session

from app.ai.types import AIMessage
from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.pc_agent.apps import SAFE_APP_ALLOWLIST

if TYPE_CHECKING:
    from app.ai.service import AIService

SENSITIVE_AUTOMATION_ACTIONS = {
    "pc_close_app",
    "pc_run_powershell",
    "pc_run_script",
    "pc_screenshot",
}

ALLOWED_AUTOMATION_ACTIONS = {
    "notify",
    "daily_summary",
    "pc_open_app",
    "pc_close_app",
    "pc_open_website",
    "pc_run_powershell",
    "pc_run_script",
    "pc_screenshot",
    "pc_volume",
}


def validate_timezone(tz_name: str) -> ZoneInfo:
    """Validate an IANA timezone name (e.g. Africa/Cairo, UTC, America/New_York)."""
    cleaned = (tz_name or "").strip() or "UTC"
    try:
        return ZoneInfo(cleaned)
    except ZoneInfoNotFoundError as exc:
        raise JarvisError(
            f"Unsupported timezone '{tz_name}'. Use a valid IANA name such as 'Africa/Cairo' or 'UTC'.",
            status_code=400,
            error_code="AUTOMATION_INVALID_TIMEZONE",
        ) from exc


def parse_clock_time(text: str) -> tuple[int, int]:
    """Extract 24-hour (hour, minute) from strings like '9 AM', '10:30 PM', '21:15'."""
    match = re.search(
        r"\b(\d{1,2})(?::(\d{2}))?\s*(am|pm|ص|م|صباحا|صباحاً|مساء|مساءً)?\b",
        text.lower(),
    )
    if not match:
        return 9, 0
    hour = int(match.group(1))
    minute = int(match.group(2) or 0)
    meridiem = (match.group(3) or "").lower()
    if meridiem in {"pm", "م", "مساء", "مساءً"} and hour < 12:
        hour += 12
    elif meridiem in {"am", "ص", "صباحا", "صباحاً"} and hour == 12:
        hour = 0
    hour = max(0, min(23, hour))
    minute = max(0, min(59, minute))
    return hour, minute


def parse_deterministic_command(
    text: str,
    *,
    timezone_name: str,
    settings: Settings,
    now_utc: Optional[datetime] = None,
) -> dict[str, Any]:
    """Parse common natural-language reminder, daily summary, startup, and threshold patterns deterministically."""
    tz = validate_timezone(timezone_name)
    now_local = (now_utc or datetime.now(timezone.utc)).astimezone(tz)
    raw = text.strip()
    lowered = raw.lower()
    delivery = "whatsapp" if "whatsapp" in lowered or "واتساب" in lowered else "hud"

    # 1. Startup PC Automation: e.g. "Open Spotify when Windows starts."
    if any(k in lowered for k in ("when windows starts", "on startup", "at startup", "عند بدء", "لما الجهاز يفتح")):
        matched_app = next((app_id for app_id in SAFE_APP_ALLOWLIST if app_id in lowered), None)
        if matched_app:
            return {
                "title": f"Launch {SAFE_APP_ALLOWLIST[matched_app].label} on Windows Startup",
                "description": raw,
                "natural_command": raw,
                "kind": "pc_automation",
                "trigger_type": "startup",
                "timezone": timezone_name,
                "action_type": "pc_open_app",
                "action_params": {"app_id": matched_app},
                "delivery_channel": delivery,
                "requires_confirmation": False,
                "parser_source": "deterministic",
            }
        # Unknown app on startup -> require confirmation & capture explicit intent safely
        return {
            "title": f"Startup Automation: {raw[:60]}",
            "description": raw,
            "natural_command": raw,
            "kind": "pc_automation",
            "trigger_type": "startup",
            "timezone": timezone_name,
            "action_type": "notify",
            "action_params": {"message": f"Startup trigger: {raw}"},
            "delivery_channel": delivery,
            "requires_confirmation": True,
            "parser_source": "deterministic",
        }

    # 2. Hardware Threshold Trigger: e.g. "Notify me when CPU temperature exceeds a configured threshold."
    if any(k in lowered for k in ("exceeds", "above", "threshold", "temperature", "cpu", "ram", "gpu", "حرارة")):
        if any(k in lowered for k in ("when", "if", "exceeds", "above", "threshold", "notify", "alert", "لما")):
            metric = "cpu_temperature_c"
            default_val = settings.automation_default_cpu_temp_threshold
            if "gpu" in lowered and ("temp" in lowered or "حرارة" in lowered):
                metric = "gpu_temperature_c"
            elif "ram" in lowered or "memory" in lowered:
                metric = "ram_percent"
                default_val = 85.0
            elif "cpu" in lowered and not ("temp" in lowered or "حرارة" in lowered):
                metric = "cpu_percent"
                default_val = 90.0

            num_match = re.search(r"(\d+(?:\.\d+)?)\s*(?:°|c|%|deg)?", lowered)
            threshold_val = float(num_match.group(1)) if num_match else default_val
            return {
                "title": f"Threshold Alert ({metric} > {threshold_val})",
                "description": raw,
                "natural_command": raw,
                "kind": "threshold_alert",
                "trigger_type": "threshold",
                "timezone": timezone_name,
                "condition_metric": metric,
                "condition_operator": "gt",
                "condition_threshold": threshold_val,
                "cooldown_minutes": 15,
                "action_type": "notify",
                "action_params": {
                    "message": f"Alert: {metric} exceeded threshold {threshold_val}."
                },
                "delivery_channel": delivery if delivery != "hud" else "both",
                "requires_confirmation": False,
                "parser_source": "deterministic",
            }

    # 3. Daily Summary: e.g. "Send me a daily summary at 10 PM."
    if "daily summary" in lowered or "summary" in lowered or "ملخص يومي" in lowered:
        hour, minute = parse_clock_time(raw)
        if not re.search(r"\d", raw):
            hour, minute = 22, 0
        return {
            "title": f"Daily Summary ({hour:02d}:{minute:02d} {timezone_name})",
            "description": raw,
            "natural_command": raw,
            "kind": "daily_summary",
            "trigger_type": "cron",
            "timezone": timezone_name,
            "cron_expr": f"{minute} {hour} * * *",
            "action_type": "daily_summary",
            "action_params": {"include_telemetry": True, "include_memory": True},
            "delivery_channel": delivery if delivery != "hud" else "both",
            "requires_confirmation": False,
            "parser_source": "deterministic",
        }

    # 4. Recurring Interval Reminder: e.g. "Every 30 minutes remind me to stretch" / "Every day at 8 AM"
    every_interval = re.search(r"\bevery\s+(\d+)\s*(minute|minutes|min|hour|hours|hr)\b", lowered)
    if every_interval:
        qty = max(1, int(every_interval.group(1)))
        unit = every_interval.group(2)
        minutes = qty * 60 if unit.startswith("h") else qty
        return {
            "title": f"Recurring Reminder (Every {qty} {unit})",
            "description": raw,
            "natural_command": raw,
            "kind": "recurring_reminder",
            "trigger_type": "interval",
            "timezone": timezone_name,
            "interval_minutes": minutes,
            "action_type": "notify",
            "action_params": {"message": raw},
            "delivery_channel": delivery,
            "requires_confirmation": False,
            "parser_source": "deterministic",
        }

    if any(k in lowered for k in ("every day", "daily", "كل يوم")):
        hour, minute = parse_clock_time(raw)
        return {
            "title": f"Daily Reminder ({hour:02d}:{minute:02d} {timezone_name})",
            "description": raw,
            "natural_command": raw,
            "kind": "recurring_reminder",
            "trigger_type": "cron",
            "timezone": timezone_name,
            "cron_expr": f"{minute} {hour} * * *",
            "action_type": "notify",
            "action_params": {"message": raw},
            "delivery_channel": delivery,
            "requires_confirmation": False,
            "parser_source": "deterministic",
        }

    # 5. Sensitive PC actions always require confirmation
    sensitive_flag = any(
        word in lowered
        for word in ("delete", "close ", "shutdown", "restart", "powershell", "script", "screenshot")
    )

    # 6. One-time relative or tomorrow reminder: e.g. "Remind me tomorrow at 9 AM." or "in 15 minutes"
    in_rel = re.search(r"\bin\s+(\d+)\s*(minute|minutes|min|hour|hours|hr)\b", lowered)
    if in_rel:
        qty = max(1, int(in_rel.group(1)))
        unit = in_rel.group(2)
        delta = timedelta(hours=qty) if unit.startswith("h") else timedelta(minutes=qty)
        target_dt = (now_local + delta).astimezone(timezone.utc)
        return {
            "title": f"Reminder: {raw[:60]}",
            "description": raw,
            "natural_command": raw,
            "kind": "one_time_reminder",
            "trigger_type": "date",
            "timezone": timezone_name,
            "run_at": target_dt.isoformat(),
            "action_type": "notify",
            "action_params": {"message": raw},
            "delivery_channel": delivery,
            "requires_confirmation": sensitive_flag,
            "parser_source": "deterministic",
        }

    hour, minute = parse_clock_time(raw)
    base_date = now_local.date()
    if "tomorrow" in lowered or "بكرة" in lowered or "غدا" in lowered or "غداً" in lowered:
        base_date = base_date + timedelta(days=1)
    candidate_local = datetime(
        base_date.year, base_date.month, base_date.day, hour, minute, tzinfo=tz
    )
    if candidate_local <= now_local:
        candidate_local = candidate_local + timedelta(days=1)

    # Check if user asked to open an allowlisted app at that scheduled time
    matched_app = next((app_id for app_id in SAFE_APP_ALLOWLIST if f"open {app_id}" in lowered), None)
    action_type = "pc_open_app" if matched_app else "notify"
    action_params = {"app_id": matched_app} if matched_app else {"message": raw}

    return {
        "title": f"{'Scheduled Task' if matched_app else 'Reminder'}: {raw[:56]}",
        "description": raw,
        "natural_command": raw,
        "kind": "scheduled_task" if matched_app else "one_time_reminder",
        "trigger_type": "date",
        "timezone": timezone_name,
        "run_at": candidate_local.astimezone(timezone.utc).isoformat(),
        "action_type": action_type,
        "action_params": action_params,
        "delivery_channel": delivery,
        "requires_confirmation": sensitive_flag or (action_type in SENSITIVE_AUTOMATION_ACTIONS),
        "parser_source": "deterministic",
    }


async def parse_natural_task(
    *,
    prompt: str,
    timezone_name: str,
    settings: Settings,
    ai_service: Optional["AIService"] = None,
    db: Optional[Session] = None,
) -> dict[str, Any]:
    """Use active LLM when available to parse arbitrary natural language, with deterministic structured fallback."""
    clean = (prompt or "").strip()
    if not clean:
        raise JarvisError(
            "Natural-language automation prompt cannot be empty.",
            status_code=400,
            error_code="AUTOMATION_EMPTY_PROMPT",
        )
    validate_timezone(timezone_name)

    # Attempt AI conversion only if a configured provider is ready
    if ai_service is not None and db is not None:
        config = ai_service.get_or_init_config(db)
        chain = ai_service._resolve_provider_chain(config)
        ready_chain = [(p, m) for (p, m) in chain if p.is_configured()]
        if ready_chain:
            provider, model = ready_chain[0]
            now_iso = datetime.now(ZoneInfo(timezone_name)).isoformat()
            system_msg = (
                "Convert the user's scheduling/automation request into STRICT valid JSON ONLY (no markdown). "
                "Allowed keys: title, kind (one_time_reminder|recurring_reminder|scheduled_task|daily_summary|threshold_alert|pc_automation), "
                "trigger_type (date|cron|interval|startup|threshold), run_at (ISO8601), cron_expr (5-field), interval_minutes (int), "
                "condition_metric (cpu_temperature_c|gpu_temperature_c|cpu_percent|ram_percent|disk_percent), condition_threshold (float), "
                "action_type (notify|daily_summary|pc_open_app|pc_close_app|pc_open_website|pc_run_powershell|pc_run_script|pc_screenshot|pc_volume), "
                "action_params (object), delivery_channel (hud|whatsapp|both), requires_confirmation (boolean). "
                f"User timezone: {timezone_name}. Current local time: {now_iso}."
            )
            try:
                resp = await provider.chat(
                    messages=[
                        AIMessage(role="system", content=system_msg),
                        AIMessage(role="user", content=clean),
                    ],
                    model=model,
                    temperature=0.1,
                    max_tokens=400,
                    timeout_seconds=min(config.timeout_seconds, 5.0),
                    max_retries=0,
                )
                json_text = re.sub(r"^```(?:json)?|```$", "", resp.content.strip(), flags=re.MULTILINE).strip()
                parsed = json.loads(json_text)
                if isinstance(parsed, dict) and parsed.get("action_type") in ALLOWED_AUTOMATION_ACTIONS:
                    parsed["timezone"] = timezone_name
                    parsed["natural_command"] = clean
                    parsed["description"] = parsed.get("description") or clean
                    if parsed["action_type"] in SENSITIVE_AUTOMATION_ACTIONS:
                        parsed["requires_confirmation"] = True
                    parsed["parser_source"] = f"ai:{provider.provider_id}"
                    return parsed
            except Exception:
                pass

    return parse_deterministic_command(
        clean,
        timezone_name=timezone_name,
        settings=settings,
    )
