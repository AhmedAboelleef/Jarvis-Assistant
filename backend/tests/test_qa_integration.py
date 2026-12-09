"""Phase 12 QA Integration & Security Verification Suite."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient

from app.core.config import Settings
from app.main import create_app


def _make_qa_settings(tmp_path: Path, with_secrets: bool = True) -> Settings:
    db_file = tmp_path / "qa_integration.db"
    log_file = tmp_path / "qa_integration.log"
    return Settings(
        APP_NAME="JARVIS-QA",
        APP_ENV="test",
        APP_VERSION="1.0.0-qa",
        DEBUG=False,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
        GEMINI_API_KEY="SECRET_QA_GEMINI_KEY_999" if with_secrets else "",
        GROQ_API_KEY="SECRET_QA_GROQ_KEY_999" if with_secrets else "",
        OPENROUTER_API_KEY="SECRET_QA_OPENROUTER_KEY_999" if with_secrets else "",
        ELEVENLABS_API_KEY="SECRET_QA_ELEVEN_KEY_999" if with_secrets else "",
        GOOGLE_TTS_API_KEY="SECRET_QA_GTTS_KEY_999" if with_secrets else "",
        OPENAI_API_KEY="SECRET_QA_OPENAI_KEY_999" if with_secrets else "",
        PC_AGENT_TOKEN="SECRET_QA_PC_TOKEN_999" if with_secrets else "",
        WHATSAPP_ACCESS_TOKEN="SECRET_QA_WA_TOKEN_999" if with_secrets else "",
        WHATSAPP_APP_SECRET="SECRET_QA_WA_SECRET_999" if with_secrets else "",
        WHATSAPP_VERIFY_TOKEN="SECRET_QA_WA_VERIFY_999" if with_secrets else "",
        TAVILY_API_KEY="SECRET_QA_TAVILY_KEY_999" if with_secrets else "",
        BRAVE_SEARCH_API_KEY="SECRET_QA_BRAVE_KEY_999" if with_secrets else "",
        SERPER_API_KEY="SECRET_QA_SERPER_KEY_999" if with_secrets else "",
    )


def test_secrets_never_leak_across_any_api_endpoint(tmp_path: Path) -> None:
    settings = _make_qa_settings(tmp_path, with_secrets=True)
    app = create_app(settings_override=settings)
    secrets_to_guard = [
        "SECRET_QA_GEMINI_KEY_999",
        "SECRET_QA_GROQ_KEY_999",
        "SECRET_QA_OPENROUTER_KEY_999",
        "SECRET_QA_ELEVEN_KEY_999",
        "SECRET_QA_GTTS_KEY_999",
        "SECRET_QA_OPENAI_KEY_999",
        "SECRET_QA_WA_TOKEN_999",
        "SECRET_QA_WA_SECRET_999",
        "SECRET_QA_WA_VERIFY_999",
        "SECRET_QA_TAVILY_KEY_999",
        "SECRET_QA_BRAVE_KEY_999",
        "SECRET_QA_SERPER_KEY_999",
    ]
    with TestClient(app) as client:
        responses = [
            client.get("/api/v1/health").text,
            client.get("/api/v1/system/info").text,
            client.get("/api/v1/system/events").text,
            client.get("/api/v1/ai/config").text,
            client.get("/api/v1/voice/settings").text,
            client.get("/api/v1/whatsapp/status").text,
            client.get("/api/v1/mobile/info").text,
            client.get("/api/v1/mobile/devices").text,
            client.get("/api/v1/automation/status").text,
            client.get("/api/v1/web/status").text,
            client.get("/api/v1/pc/status", headers={"X-Jarvis-PC-Token": "SECRET_QA_PC_TOKEN_999"}).text,
        ]
        combined = "\n".join(responses)
        for secret in secrets_to_guard:
            assert secret not in combined


def test_cross_module_websocket_automation_and_restart_persistence(tmp_path: Path) -> None:
    settings1 = _make_qa_settings(tmp_path, with_secrets=False)
    app1 = create_app(settings_override=settings1)

    with TestClient(app1) as client1:
        # Check complete unified ToolRegistry across Phases 1-11
        tool_names = set(client1.app.state.ai_service._tools.names)
        expected_tools = {
            "get_system_health",
            "save_memory",
            "pc_get_telemetry",
            "pc_open_app",
            "pc_request_sensitive_action",
            "whatsapp_schedule_reminder",
            "automation_create_task",
            "web_search",
            "web_research_question",
        }
        assert expected_tools.issubset(tool_names)

        # Create reminder + listen over live WebSocket for broadcast_json notification!
        rem = client1.post(
            "/api/v1/automation/tasks",
            json={
                "title": "QA Broadcast Alert",
                "kind": "recurring_reminder",
                "trigger_type": "interval",
                "interval_minutes": 30,
                "action_type": "notify",
                "action_params": {"message": "All subsystems green."},
                "delivery_channel": "hud",
            },
        )
        assert rem.status_code == 200
        task_id = rem.json()["task"]["id"]

        with client1.websocket_connect("/ws") as ws:
            welcome = ws.receive_json()
            assert welcome["type"] == "system.welcome"

            trigger_res = client1.post(f"/api/v1/automation/tasks/{task_id}/run")
            assert trigger_res.status_code == 200
            assert trigger_res.json()["history"]["status"] == "executed"

            event_frame = ws.receive_json()
            assert event_frame["type"] == "system.event"
            assert "All subsystems green" in event_frame["data"]["message"]

        # Save memory, change web search provider, trigger PC Emergency STOP before restart
        client1.post("/api/v1/memory", json={"category": "project", "content": "QA Verified"})
        client1.put("/api/v1/web/config", json={"active_provider": "searxng"})
        pc_token = client1.get("/api/v1/pc/session").json()["token"]
        client1.post(
            "/api/v1/pc/emergency-stop",
            json={"reason": "QA restart check"},
            headers={"X-Jarvis-PC-Token": pc_token},
        )

    # Restart full application on same SQLite database and verify all persisted states
    settings2 = _make_qa_settings(tmp_path, with_secrets=False)
    app2 = create_app(settings_override=settings2)
    with TestClient(app2) as client2:
        memories = client2.get("/api/v1/memory").json()
        assert any(m["content"] == "QA Verified" for m in memories)

        assert client2.get("/api/v1/web/status").json()["active_provider"] == "searxng"

        pc_token2 = client2.get("/api/v1/pc/session").json()["token"]
        assert client2.get("/api/v1/pc/status", headers={"X-Jarvis-PC-Token": pc_token2}).json()["emergency_stopped"] is True

        tasks = client2.get("/api/v1/automation/tasks").json()["tasks"]
        assert any(t["id"] == task_id and t["status"] == "active" for t in tasks)
