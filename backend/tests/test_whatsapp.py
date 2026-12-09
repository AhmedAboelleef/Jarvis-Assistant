"""Tests for Phase 8: Official Meta WhatsApp Cloud API integration, security, AI/PC tools, policy & scheduling."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import hashlib
import hmac
import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import psutil
import pytest

from app.ai.types import AIResponse, TokenUsage, ToolCall
from app.core.config import Settings
from app.db.models import WhatsAppContact
from app.main import create_app


def _sign_payload(raw: bytes, app_secret: str) -> str:
    digest = hmac.new(app_secret.encode("utf-8"), raw, hashlib.sha256).hexdigest()
    return f"sha256={digest}"


def _make_wa_client(
    tmp_path: Path,
    *,
    configured: bool = True,
) -> tuple[TestClient, list[dict]]:
    sent_requests: list[dict] = []

    def _mock_graph_handler(request: httpx.Request) -> httpx.Response:
        if request.method == "POST" and request.url.path.endswith("/messages"):
            body = json.loads(request.content.decode("utf-8"))
            sent_requests.append(body)
            return httpx.Response(
                200,
                json={"messaging_product": "whatsapp", "messages": [{"id": f"wamid.out.{len(sent_requests)}"}]},
            )
        if request.method == "GET" and "display_phone_number" in str(request.url):
            return httpx.Response(
                200,
                json={
                    "id": "109876543210",
                    "display_phone_number": "+20 100 123 4567",
                    "verified_name": "JARVIS Personal Hub",
                    "quality_rating": "GREEN",
                },
            )
        return httpx.Response(404, json={"error": {"message": "Unknown Graph endpoint"}})

    db_file = tmp_path / "whatsapp_test.db"
    log_file = tmp_path / "whatsapp_test.log"
    sandbox_dir = tmp_path / "sandbox"
    sandbox_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        APP_NAME="JARVIS-WA-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
        PC_ALLOWED_DIRS=str(sandbox_dir),
        WHATSAPP_ENABLED=True,
        WHATSAPP_GRAPH_VERSION="v21.0",
        WHATSAPP_PHONE_NUMBER_ID="109876543210" if configured else "",
        WHATSAPP_BUSINESS_ACCOUNT_ID="999888777" if configured else "",
        WHATSAPP_ACCESS_TOKEN="EAAG_TEST_SUPER_SECRET_TOKEN" if configured else "",
        WHATSAPP_VERIFY_TOKEN="verify-secret-123" if configured else "",
        WHATSAPP_APP_SECRET="meta-app-secret-xyz" if configured else "",
        WHATSAPP_ALLOWED_NUMBERS="201001234567",
    )
    app = create_app(settings_override=settings)
    if configured:
        app.state.whatsapp_service.client._transport = httpx.MockTransport(_mock_graph_handler)
    return TestClient(app), sent_requests


def test_unconfigured_whatsapp_never_fakes_operational_status(tmp_path: Path) -> None:
    client, _ = _make_wa_client(tmp_path, configured=False)
    with client:
        status = client.get("/api/v1/whatsapp/status")
        assert status.status_code == 200
        body = status.json()
        assert body["operational"] is False
        assert "WHATSAPP_ACCESS_TOKEN" in body["missing_env_vars"]
        assert "WHATSAPP_PHONE_NUMBER_ID" in body["missing_env_vars"]

        probe = client.post("/api/v1/whatsapp/verify-connection")
        assert probe.status_code == 503
        assert probe.json()["error"]["code"] == "WHATSAPP_NOT_CONFIGURED"

        wh_get = client.get("/api/v1/whatsapp/webhook?hub.mode=subscribe&hub.verify_token=x&hub.challenge=1")
        assert wh_get.status_code == 503

        wh_post = client.post("/api/v1/whatsapp/webhook", json={"entry": []})
        assert wh_post.status_code == 503
        assert wh_post.json()["error"]["code"] == "WHATSAPP_APP_SECRET_MISSING"


def test_webhook_verification_signature_allowlist_and_secret_protection(tmp_path: Path) -> None:
    client, sent = _make_wa_client(tmp_path, configured=True)
    with client:
        # Correct challenge verification
        ok_get = client.get(
            "/api/v1/whatsapp/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "verify-secret-123",
                "hub.challenge": "987654321",
            },
        )
        assert ok_get.status_code == 200
        assert ok_get.text == "987654321"

        # Wrong verify token rejected
        bad_get = client.get(
            "/api/v1/whatsapp/webhook",
            params={
                "hub.mode": "subscribe",
                "hub.verify_token": "wrong",
                "hub.challenge": "123",
            },
        )
        assert bad_get.status_code == 403

        # Unsigned webhook POST rejected
        payload_bytes = json.dumps({"object": "whatsapp_business_account", "entry": []}).encode("utf-8")
        unsigned = client.post(
            "/api/v1/whatsapp/webhook",
            content=payload_bytes,
            headers={"Content-Type": "application/json"},
        )
        assert unsigned.status_code == 401
        assert unsigned.json()["error"]["code"] == "WHATSAPP_INVALID_SIGNATURE"

        # Signed webhook from UNAUTHORIZED phone number is blocked and never triggers reply
        unapproved_payload = json.dumps(
            {
                "object": "whatsapp_business_account",
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "contacts": [{"wa_id": "201999999999", "profile": {"name": "Stranger"}}],
                                    "messages": [
                                        {
                                            "from": "201999999999",
                                            "id": "wamid.unauth.1",
                                            "type": "text",
                                            "text": {"body": "Open Notepad"},
                                        }
                                    ],
                                }
                            }
                        ]
                    }
                ],
            }
        ).encode("utf-8")
        sig = _sign_payload(unapproved_payload, "meta-app-secret-xyz")
        res = client.post(
            "/api/v1/whatsapp/webhook",
            content=unapproved_payload,
            headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
        )
        assert res.status_code == 200
        assert res.json()["rejected_count"] == 1
        assert len(sent) == 0  # No Graph API reply sent

        # Verify access token / secret never exposed anywhere in API responses
        status_text = client.get("/api/v1/whatsapp/status").text
        logs_text = client.get("/api/v1/whatsapp/messages").text
        assert "EAAG_TEST_SUPER_SECRET_TOKEN" not in status_text + logs_text
        assert "meta-app-secret-xyz" not in status_text + logs_text
        assert "verify-secret-123" not in status_text + logs_text

        # Verify Graph API connection probe works cleanly
        probe = client.post("/api/v1/whatsapp/verify-connection")
        assert probe.status_code == 200
        assert probe.json()["verified_name"] == "JARVIS Personal Hub"


def test_whatsapp_ai_pc_check_notepad_context_and_remote_confirmation(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, sent = _make_wa_client(tmp_path, configured=True)
    with client:
        # Configure mock Groq AI provider to invoke real PC tools cleanly
        client.put("/api/v1/ai/config", json={"active_provider": "groq", "fallback_enabled": False})
        groq = client.app.state.ai_service.providers["groq"]
        groq._api_key = "test-groq-key"

        seen_prompts: list[list] = []
        opened_pids: list[int] = []

        async def fake_groq_chat(messages, model, **kwargs):
            seen_prompts.append(messages)
            last_msg = messages[-1]
            # Step 2 after pc_get_telemetry tool response
            if last_msg.role == "tool" and last_msg.name == "pc_get_telemetry":
                tele = json.loads(last_msg.content)
                return AIResponse(
                    content=f"PC status: CPU {tele['cpu']['percent']}%, RAM {tele['memory']['percent']}% used.",
                    provider="groq",
                    model=model,
                    usage=TokenUsage(prompt_tokens=30, completion_tokens=20, total_tokens=50),
                )
            if last_msg.role == "tool" and last_msg.name == "pc_open_app":
                info = json.loads(last_msg.content)
                if info.get("pid"):
                    opened_pids.append(int(info["pid"]))
                return AIResponse(
                    content=f"Notepad is now open (PID {info.get('pid')}).",
                    provider="groq",
                    model=model,
                    usage=TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                )
            if last_msg.role == "tool" and last_msg.name == "pc_request_sensitive_action":
                return AIResponse(
                    content="Closing Notepad requires your confirmation.",
                    provider="groq",
                    model=model,
                    usage=TokenUsage(prompt_tokens=20, completion_tokens=12, total_tokens=32),
                )

            user_text = last_msg.content.lower()
            if "check my computer" in user_text:
                return AIResponse(
                    content="",
                    provider="groq",
                    model=model,
                    tool_calls=[ToolCall(id="tc_tel", name="pc_get_telemetry", arguments={})],
                )
            if "open notepad" in user_text:
                return AIResponse(
                    content="",
                    provider="groq",
                    model=model,
                    tool_calls=[
                        ToolCall(id="tc_np", name="pc_open_app", arguments={"app_id": "notepad"})
                    ],
                )
            if "close notepad" in user_text:
                return AIResponse(
                    content="",
                    provider="groq",
                    model=model,
                    tool_calls=[
                        ToolCall(
                            id="tc_close",
                            name="pc_request_sensitive_action",
                            arguments={"action": "close_app", "target": "notepad"},
                        )
                    ],
                )
            return AIResponse(content="Standing by, sir.", provider="groq", model=model)

        monkeypatch.setattr(groq, "chat", fake_groq_chat)

        def send_inbound(wamid: str, text: str):
            raw = json.dumps(
                {
                    "entry": [
                        {
                            "changes": [
                                {
                                    "value": {
                                        "contacts": [{"wa_id": "201001234567", "profile": {"name": "Ahmed"}}],
                                        "messages": [
                                            {
                                                "from": "+201001234567",
                                                "id": wamid,
                                                "type": "text",
                                                "text": {"body": text},
                                            }
                                        ],
                                    }
                                }
                            ]
                        }
                    ]
                }
            ).encode("utf-8")
            sig = _sign_payload(raw, "meta-app-secret-xyz")
            return client.post(
                "/api/v1/whatsapp/webhook",
                content=raw,
                headers={"Content-Type": "application/json", "X-Hub-Signature-256": sig},
            )

        # 1. "JARVIS, check my computer." -> Real psutil telemetry returned over WhatsApp
        r1 = send_inbound("wamid.in.1", "JARVIS, check my computer.")
        assert r1.status_code == 200
        assert r1.json()["processed"][0]["status"] == "replied"
        assert "PC status: CPU" in sent[-1]["text"]["body"]

        # 2. "Open Notepad on my computer." -> Preserves prior conversation context & opens Notepad
        r2 = send_inbound("wamid.in.2", "Open Notepad on my computer.")
        assert r2.status_code == 200
        assert "Notepad is now open" in sent[-1]["text"]["body"]
        assert any("PC status: CPU" in m.content for m in seen_prompts[-1] if m.role == "assistant")

        # 3. "Close Notepad" -> Requests confirmation with APPROVE <id>, then WhatsApp APPROVE executes it
        r3 = send_inbound("wamid.in.3", "Close Notepad")
        assert r3.status_code == 200
        confirm_reply = sent[-1]["text"]["body"]
        assert "APPROVE " in confirm_reply
        conf_id = confirm_reply.split("APPROVE ")[1].split("`")[0].strip()

        r4 = send_inbound("wamid.in.4", f"APPROVE {conf_id}")
        assert r4.status_code == 200
        assert "Confirmed and executed 'close_app'" in sent[-1]["text"]["body"]

        # Ensure spawned Notepad test process is cleaned up
        for pid in opened_pids:
            if psutil.pid_exists(pid):
                try:
                    psutil.Process(pid).terminate()
                except psutil.Error:
                    pass


def test_whatsapp_24h_policy_templates_opt_out_and_scheduler(tmp_path: Path) -> None:
    client, sent = _make_wa_client(tmp_path, configured=True)
    with client:
        # Seeded env contact has NO last_inbound_at -> outside 24h window
        blocked_text = client.post(
            "/api/v1/whatsapp/send-text",
            json={"phone_number": "201001234567", "body": "Proactive ping"},
        )
        assert blocked_text.status_code == 403
        assert blocked_text.json()["error"]["code"] == "WHATSAPP_OUTSIDE_24H_WINDOW"

        # Approved Meta template succeeds even outside 24h window
        tpl_res = client.post(
            "/api/v1/whatsapp/send-template",
            json={
                "phone_number": "201001234567",
                "template_name": "jarvis_notification",
                "language_code": "en_US",
                "body_params": ["Backup Complete"],
            },
        )
        assert tpl_res.status_code == 200
        assert sent[-1]["type"] == "template"
        assert sent[-1]["template"]["name"] == "jarvis_notification"

        # Schedule a recurring template notification due immediately -> runs & advances next_run_at
        sched = client.post(
            "/api/v1/whatsapp/schedules",
            json={
                "phone_number": "201001234567",
                "kind": "notification",
                "title": "Hourly Digest",
                "message": "Systems nominal",
                "delay_minutes": 0,
                "cron_interval_minutes": 60,
                "use_template": True,
            },
        )
        assert sched.status_code == 200
        sched_id = sched.json()["id"]

        sweep = client.post("/api/v1/whatsapp/schedules/process-due")
        assert sweep.status_code == 200
        assert sweep.json()["dispatched"] == 1
        assert sent[-1]["type"] == "template"

        schedules = client.get("/api/v1/whatsapp/schedules").json()["schedules"]
        matched = next(item for item in schedules if item["id"] == sched_id)
        assert matched["status"] == "active_recurring"

        # Simulate active 24h window and send free-form reminder
        with client.app.state.session_factory() as db:
            contact = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == "201001234567").first()
            contact.last_inbound_at = datetime.now(timezone.utc) - timedelta(minutes=10)
            db.commit()

        rem = client.post(
            "/api/v1/whatsapp/schedules",
            json={
                "phone_number": "201001234567",
                "kind": "reminder",
                "title": "Standup",
                "message": "Team sync in 5 minutes",
                "delay_minutes": 0,
                "use_template": False,
            },
        )
        assert rem.status_code == 200

        sweep2 = client.post("/api/v1/whatsapp/schedules/process-due")
        assert sweep2.status_code == 200
        assert sweep2.json()["dispatched"] == 1
        assert sent[-1]["type"] == "text"
        assert "[Standup]" in sent[-1]["text"]["body"]

        # Opt-out via STOP webhook enforces policy block on outbound messages
        stop_raw = json.dumps(
            {
                "entry": [
                    {
                        "changes": [
                            {
                                "value": {
                                    "messages": [
                                        {
                                            "from": "201001234567",
                                            "id": "wamid.stop.1",
                                            "type": "text",
                                            "text": {"body": "STOP"},
                                        }
                                    ]
                                }
                            }
                        ]
                    }
                ]
            }
        ).encode("utf-8")
        client.post(
            "/api/v1/whatsapp/webhook",
            content=stop_raw,
            headers={
                "Content-Type": "application/json",
                "X-Hub-Signature-256": _sign_payload(stop_raw, "meta-app-secret-xyz"),
            },
        )

        opted_out_try = client.post(
            "/api/v1/whatsapp/send-template",
            json={
                "phone_number": "201001234567",
                "template_name": "jarvis_notification",
                "language_code": "en_US",
                "body_params": ["Test"],
            },
        )
        assert opted_out_try.status_code == 403
        assert opted_out_try.json()["error"]["code"] == "WHATSAPP_OPTED_OUT"
