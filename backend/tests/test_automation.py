"""Comprehensive tests for Phase 10: APScheduler Automation Engine, NL parsing, triggers & restart persistence."""

from __future__ import annotations

from datetime import datetime, timezone
import json
from pathlib import Path
from zoneinfo import ZoneInfo

from fastapi.testclient import TestClient
import httpx

from app.core.config import Settings
from app.main import create_app


def _make_auto_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "automation_test.db"
    log_file = tmp_path / "automation_test.log"
    settings = Settings(
        APP_NAME="JARVIS-Auto-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
        AUTOMATION_DEFAULT_TIMEZONE="Africa/Cairo",
        AUTOMATION_DEFAULT_CPU_TEMP_THRESHOLD=80.0,
        AUTOMATION_THRESHOLD_POLL_SECONDS=30,
        WHATSAPP_ENABLED=True,
        WHATSAPP_PHONE_NUMBER_ID="109876543210",
        WHATSAPP_ACCESS_TOKEN="test_wa_token",
        WHATSAPP_VERIFY_TOKEN="verify_wa",
        WHATSAPP_APP_SECRET="secret_wa",
        WHATSAPP_ALLOWED_NUMBERS="201001234567",
    )
    app = create_app(settings_override=settings)
    return TestClient(app)


def test_natural_language_examples_timezone_and_whatsapp_delivery(tmp_path: Path) -> None:
    wa_sent: list[dict] = []

    def _mock_wa(request: httpx.Request) -> httpx.Response:
        wa_sent.append(json.loads(request.content.decode("utf-8")))
        return httpx.Response(200, json={"messages": [{"id": "wamid.auto.1"}]})

    client = _make_auto_client(tmp_path)
    with client:
        client.app.state.whatsapp_service.client._transport = httpx.MockTransport(_mock_wa)

        # 1. "Remind me tomorrow at 9 AM." with timezone support
        r1 = client.post(
            "/api/v1/automation/parse",
            json={
                "prompt": "Remind me tomorrow at 9 AM.",
                "timezone": "America/New_York",
                "auto_create": True,
            },
        )
        assert r1.status_code == 200
        t1 = r1.json()["created_task"]
        assert t1["kind"] == "one_time_reminder"
        assert t1["trigger_type"] == "date"
        assert t1["timezone"] == "America/New_York"
        local_fire = datetime.fromisoformat(t1["run_at"]).astimezone(ZoneInfo("America/New_York"))
        assert local_fire.hour == 9 and local_fire.minute == 0

        # 2. "Send me a daily summary at 10 PM."
        r2 = client.post(
            "/api/v1/automation/parse",
            json={
                "prompt": "Send me a daily summary at 10 PM.",
                "timezone": "Africa/Cairo",
                "auto_create": True,
                "delivery_channel": "both",
            },
        )
        assert r2.status_code == 200
        t2 = r2.json()["created_task"]
        assert t2["kind"] == "daily_summary"
        assert t2["trigger_type"] == "cron"
        assert t2["cron_expr"] == "0 22 * * *"

        # Trigger daily summary now and check HUD + WhatsApp template delivery + history
        run_sum = client.post(f"/api/v1/automation/tasks/{t2['id']}/run")
        assert run_sum.status_code == 200
        assert run_sum.json()["history"]["status"] == "executed"
        assert "JARVIS Daily Summary" in run_sum.json()["history"]["summary"]
        assert len(wa_sent) == 1

        # 3. "Open Spotify when Windows starts."
        r3 = client.post(
            "/api/v1/automation/parse",
            json={"prompt": "Open Spotify when Windows starts.", "auto_create": True},
        )
        assert r3.status_code == 200
        t3 = r3.json()["created_task"]
        assert t3["kind"] == "pc_automation"
        assert t3["trigger_type"] == "startup"
        assert t3["action_type"] == "pc_open_app"
        assert t3["action_params"]["app_id"] == "spotify"

        # 4. "Notify me when CPU temperature exceeds a configured threshold."
        r4 = client.post(
            "/api/v1/automation/parse",
            json={
                "prompt": "Notify me when CPU temperature exceeds a configured threshold.",
                "auto_create": True,
            },
        )
        assert r4.status_code == 200
        t4 = r4.json()["created_task"]
        assert t4["kind"] == "threshold_alert"
        assert t4["trigger_type"] == "threshold"
        assert t4["condition_metric"] == "cpu_temperature_c"
        assert t4["condition_threshold"] == 80.0

        # Threshold below -> does not trigger; threshold exceeded -> fires & respects cooldown
        below = client.post(
            "/api/v1/automation/thresholds/evaluate",
            json={
                "telemetry_override": {
                    "temperatures": {
                        "available": True,
                        "sensors": [{"sensor": "coretemp", "label": "CPU Package", "current_c": 65.0}],
                    }
                }
            },
        )
        assert below.status_code == 200
        assert below.json()["triggered"] == 0

        breach = client.post(
            "/api/v1/automation/thresholds/evaluate",
            json={
                "telemetry_override": {
                    "temperatures": {
                        "available": True,
                        "sensors": [{"sensor": "coretemp", "label": "CPU Package", "current_c": 88.5}],
                    }
                }
            },
        )
        assert breach.status_code == 200
        assert breach.json()["triggered"] == 1

        # Second immediate check hits cooldown cleanly without duplicate alert
        cooldown = client.post(
            "/api/v1/automation/thresholds/evaluate",
            json={
                "telemetry_override": {
                    "temperatures": {
                        "available": True,
                        "sensors": [{"sensor": "coretemp", "label": "CPU Package", "current_c": 91.0}],
                    }
                }
            },
        )
        assert cooldown.json()["triggered"] == 0


def test_sensitive_automation_requires_confirmation_and_persists_across_restart(
    tmp_path: Path, monkeypatch
) -> None:
    launched: list[str] = []

    def _fake_open_app(db, app_id: str, actor: str = "user"):
        launched.append(f"{actor}:{app_id}")
        return {"app_id": app_id, "label": app_id.title(), "pid": 4242}

    # Boot 1: Create startup task + sensitive cron task + recurring reminder, then pause/cancel
    client1 = _make_auto_client(tmp_path)
    with client1:
        assert client1.get("/api/v1/automation/status").json()["scheduler_running"] is True

        # Sensitive task (pc_close_app) must require confirmation before executing
        sens = client1.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Close Notepad nightly",
                "kind": "pc_automation",
                "trigger_type": "cron",
                "cron_expr": "0 23 * * *",
                "action_type": "pc_close_app",
                "action_params": {"app_id": "notepad"},
            },
        )
        assert sens.status_code == 200
        sens_id = sens.json()["task"]["id"]
        assert sens.json()["task"]["requires_confirmation"] is True

        # Running before confirmation pauses task in awaiting_confirmation
        run_unconfirmed = client1.post(f"/api/v1/automation/tasks/{sens_id}/run")
        assert run_unconfirmed.status_code == 200
        assert run_unconfirmed.json()["task"]["status"] == "awaiting_confirmation"
        assert run_unconfirmed.json()["history"]["status"] == "pending_confirmation"

        # Confirm executes cleanly
        confirm_res = client1.post(f"/api/v1/automation/tasks/{sens_id}/confirm")
        assert confirm_res.status_code == 200
        assert confirm_res.json()["history"]["status"] == "executed"

        # Create a recurring task & a startup task to verify restart persistence
        rec = client1.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Hydration Check",
                "kind": "recurring_reminder",
                "trigger_type": "interval",
                "interval_minutes": 45,
                "action_type": "notify",
                "action_params": {"message": "Drink water"},
            },
        )
        rec_id = rec.json()["task"]["id"]

        startup = client1.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Auto Launch Notepad on Startup",
                "kind": "pc_automation",
                "trigger_type": "startup",
                "action_type": "pc_open_app",
                "action_params": {"app_id": "notepad"},
            },
        )
        startup_id = startup.json()["task"]["id"]

        # Test cancel on a disposable task
        disp = client1.post(
            "/api/v1/automation/tasks",
            json={
                "title": "Disposable",
                "kind": "recurring_reminder",
                "trigger_type": "interval",
                "interval_minutes": 10,
            },
        )
        disp_id = disp.json()["task"]["id"]
        cancelled = client1.delete(f"/api/v1/automation/tasks/{disp_id}")
        assert cancelled.status_code == 200
        assert cancelled.json()["task"]["status"] == "cancelled"

    # Boot 2 (simulate full application restart on same SQLite DB!)
    client2 = _make_auto_client(tmp_path)
    monkeypatch.setattr(client2.app.state.pc_agent_service, "open_app", _fake_open_app)
    with client2:
        tasks = client2.get("/api/v1/automation/tasks").json()["tasks"]
        by_id = {t["id"]: t for t in tasks}

        # Startup task executed automatically on restart!
        assert "automation:notepad" in launched
        assert by_id[startup_id]["run_count"] == 1
        assert by_id[startup_id]["last_status"] == "executed"

        # Recurring interval task reloaded into APScheduler on restart!
        assert by_id[rec_id]["status"] == "active"
        assert client2.app.state.automation_service._scheduler.get_job(rec_id) is not None

        # Cancelled task stays cancelled & NOT scheduled in APScheduler!
        assert by_id[disp_id]["status"] == "cancelled"
        assert client2.app.state.automation_service._scheduler.get_job(disp_id) is None

        # Automation history persisted across restart
        hist = client2.get("/api/v1/automation/history").json()["history"]
        assert any(h["task_id"] == startup_id and h["trigger_source"] == "startup" for h in hist)
        assert any(h["task_id"] == sens_id and h["status"] == "executed" for h in hist)

        # Verify AI tools include Phase 10 automation tools
        assert "automation_create_task" in client2.app.state.ai_service._tools.names
        assert "automation_cancel_task" in client2.app.state.ai_service._tools.names
