"""Comprehensive tests for Phase 7: Windows PC Agent security, telemetry, apps, files, automation, and AI tools."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
from PIL import Image
import psutil

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.main import create_app


def _make_pc_client(tmp_path: Path) -> tuple[TestClient, Path, Path]:
    db_file = tmp_path / "pc_agent_test.db"
    log_file = tmp_path / "pc_agent_test.log"
    sandbox_dir = tmp_path / "sandbox"
    sandbox_dir.mkdir(parents=True, exist_ok=True)
    screenshots_dir = tmp_path / "screenshots"
    screenshots_dir.mkdir(parents=True, exist_ok=True)

    settings = Settings(
        APP_NAME="JARVIS-PC-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
        PC_ALLOWED_DIRS=str(sandbox_dir),
        PC_ALLOWED_DOMAINS="github.com,docs.python.org",
        PC_SCREENSHOTS_DIR=str(screenshots_dir),
    )
    app = create_app(settings_override=settings)
    client = TestClient(app)
    return client, sandbox_dir, screenshots_dir


def _auth_headers(client: TestClient) -> dict[str, str]:
    res = client.get("/api/v1/pc/session")
    assert res.status_code == 200
    token = res.json()["token"]
    return {"X-Jarvis-PC-Token": token}


def test_pc_agent_authentication_and_loopback_guard(tmp_path: Path) -> None:
    client, _, _ = _make_pc_client(tmp_path)
    with client:
        # Missing token -> 401
        unauth = client.get("/api/v1/pc/status")
        assert unauth.status_code == 401
        assert unauth.json()["error"]["code"] == "PC_AUTH_REQUIRED"

        # Invalid token -> 401
        bad = client.get("/api/v1/pc/status", headers={"X-Jarvis-PC-Token": "wrong-token"})
        assert bad.status_code == 401

        # Remote IP rejected -> 403
        sec = client.app.state.pc_agent_service.security
        try:
            sec.verify_loopback("203.0.113.42")
            raise AssertionError("Expected PC_REMOTE_ACCESS_DENIED")
        except JarvisError as exc:
            assert exc.status_code == 403
            assert exc.error_code == "PC_REMOTE_ACCESS_DENIED"

        # Authenticated local call succeeds
        headers = _auth_headers(client)
        ok = client.get("/api/v1/pc/status", headers=headers)
        assert ok.status_code == 200
        body = ok.json()
        assert body["emergency_stopped"] is False
        assert any(app["id"] == "notepad" for app in body["allowed_apps"])
        assert any(app["id"] == "calculator" for app in body["allowed_apps"])


def test_real_psutil_telemetry_and_processes(tmp_path: Path) -> None:
    client, _, _ = _make_pc_client(tmp_path)
    with client:
        headers = _auth_headers(client)
        res = client.get("/api/v1/pc/telemetry?include_processes=true&process_limit=6", headers=headers)
        assert res.status_code == 200
        data = res.json()
        assert data["cpu"]["logical_cores"] >= 1
        assert data["memory"]["total_gb"] > 0
        assert len(data["disks"]) >= 1
        assert isinstance(data["network"]["connected"], bool)
        assert len(data["processes"]) >= 1
        assert "gpu" in data and "temperatures" in data


def test_safe_apps_notepad_and_calculator_and_allowlist(tmp_path: Path) -> None:
    client, _, _ = _make_pc_client(tmp_path)
    with client:
        headers = _auth_headers(client)

        # Disallowed shell / arbitrary executable blocked and audited
        blocked = client.post(
            "/api/v1/pc/apps/open",
            json={"app_id": "powershell"},
            headers=headers,
        )
        assert blocked.status_code == 403
        assert blocked.json()["error"]["code"] == "PC_APP_NOT_ALLOWED"

        # Open safe app: Notepad
        opened_np = client.post("/api/v1/pc/apps/open", json={"app_id": "notepad"}, headers=headers)
        assert opened_np.status_code == 200
        np_pid = opened_np.json()["pid"]
        assert isinstance(np_pid, int) and np_pid > 0

        # Open safe app: Calculator
        opened_calc = client.post(
            "/api/v1/pc/apps/open",
            json={"app_id": "calculator"},
            headers=headers,
        )
        assert opened_calc.status_code == 200

        # Clean up exact launched Notepad PID if still alive and verify confirmation-gated close
        close_req = client.post("/api/v1/pc/apps/close", json={"app_id": "notepad"}, headers=headers)
        assert close_req.status_code == 200
        assert close_req.json()["status"] == "pending_confirmation"
        conf_id = close_req.json()["confirmation"]["id"]

        approved = client.post(f"/api/v1/pc/confirmations/{conf_id}/approve", headers=headers)
        assert approved.status_code == 200
        assert approved.json()["status"] == "executed"

        # Clean up calculator process if still running
        close_calc_req = client.post(
            "/api/v1/pc/apps/close", json={"app_id": "calculator"}, headers=headers
        )
        calc_conf_id = close_calc_req.json()["confirmation"]["id"]
        client.post(f"/api/v1/pc/confirmations/{calc_conf_id}/approve", headers=headers)
        if psutil.pid_exists(np_pid):
            try:
                psutil.Process(np_pid).terminate()
            except psutil.Error:
                pass

        # Disallowed website domain rejected
        bad_site = client.post(
            "/api/v1/pc/apps/website",
            json={"url": "https://evil-untrusted.example/phish"},
            headers=headers,
        )
        assert bad_site.status_code == 403
        assert bad_site.json()["error"]["code"] == "PC_DOMAIN_NOT_ALLOWED"


def test_sandboxed_files_and_explicit_delete_confirmation(tmp_path: Path) -> None:
    client, sandbox_dir, _ = _make_pc_client(tmp_path)
    with client:
        headers = _auth_headers(client)

        # Create folder inside sandbox
        sub_dir = sandbox_dir / "reports"
        mk_res = client.post("/api/v1/pc/files/mkdir", json={"path": str(sub_dir)}, headers=headers)
        assert mk_res.status_code == 200
        assert sub_dir.is_dir()

        sample_file = sub_dir / "status_note.txt"
        sample_file.write_text("JARVIS PC Agent diagnostic verification note.", encoding="utf-8")

        # Search and read document
        search_res = client.post(
            "/api/v1/pc/files/search",
            json={"query": "status_note", "kind": "file", "directory": str(sandbox_dir)},
            headers=headers,
        )
        assert search_res.status_code == 200
        assert any(item["name"] == "status_note.txt" for item in search_res.json()["items"])

        read_res = client.post(
            "/api/v1/pc/files/read", json={"path": str(sample_file)}, headers=headers
        )
        assert read_res.status_code == 200
        assert "diagnostic verification note" in read_res.json()["content"]

        # Protected credential / .env file blocked
        secret_file = sandbox_dir / ".env"
        secret_file.write_text("SECRET_KEY=topsecret", encoding="utf-8")
        secret_res = client.post(
            "/api/v1/pc/files/read", json={"path": str(secret_file)}, headers=headers
        )
        assert secret_res.status_code == 403
        assert secret_res.json()["error"]["code"] == "PC_PROTECTED_FILE"

        # Outside sandbox blocked
        outside_res = client.post(
            "/api/v1/pc/files/read", json={"path": "C:/Windows/win.ini"}, headers=headers
        )
        assert outside_res.status_code == 403
        assert outside_res.json()["error"]["code"] == "PC_PATH_FORBIDDEN"

        # Delete MUST require explicit confirmation first
        del_req = client.post(
            "/api/v1/pc/files/delete", json={"path": str(sample_file)}, headers=headers
        )
        assert del_req.status_code == 200
        assert del_req.json()["status"] == "pending_confirmation"
        assert sample_file.exists()  # Must NOT be deleted yet!

        # Rejecting keeps the file intact
        conf_id = del_req.json()["confirmation"]["id"]
        rej = client.post(f"/api/v1/pc/confirmations/{conf_id}/reject", headers=headers)
        assert rej.status_code == 200
        assert sample_file.exists()

        # Re-request and approve -> now deletes file cleanly
        del_req2 = client.post(
            "/api/v1/pc/files/delete", json={"path": str(sample_file)}, headers=headers
        )
        conf_id2 = del_req2.json()["confirmation"]["id"]
        app_res = client.post(f"/api/v1/pc/confirmations/{conf_id2}/approve", headers=headers)
        assert app_res.status_code == 200
        assert not sample_file.exists()


def test_automation_powershell_scripts_screenshot_and_emergency_stop(
    tmp_path: Path, monkeypatch
) -> None:
    client, _, screenshots_dir = _make_pc_client(tmp_path)
    monkeypatch.setattr("pyautogui.screenshot", lambda: Image.new("RGB", (64, 64), color="cyan"))

    with client:
        headers = _auth_headers(client)

        # Reject unapproved arbitrary PowerShell command ID
        bad_ps = client.post(
            "/api/v1/pc/automation/powershell",
            json={"command_id": "Remove-Item C:\\Windows"},
            headers=headers,
        )
        assert bad_ps.status_code == 403
        assert bad_ps.json()["error"]["code"] == "PC_POWERSHELL_NOT_ALLOWED"

        # Predefined PowerShell requires confirmation, then succeeds
        ps_req = client.post(
            "/api/v1/pc/automation/powershell",
            json={"command_id": "windows_version"},
            headers=headers,
        )
        assert ps_req.status_code == 200
        ps_conf_id = ps_req.json()["confirmation"]["id"]
        ps_exec = client.post(f"/api/v1/pc/confirmations/{ps_conf_id}/approve", headers=headers)
        assert ps_exec.status_code == 200
        assert ps_exec.json()["result"]["returncode"] == 0
        assert "Windows" in ps_exec.json()["result"]["stdout"]

        # Approved script execution (scripts/approved/system_summary.py)
        sc_req = client.post(
            "/api/v1/pc/automation/script",
            json={"script_name": "system_summary.py"},
            headers=headers,
        )
        assert sc_req.status_code == 200
        sc_conf_id = sc_req.json()["confirmation"]["id"]
        sc_exec = client.post(f"/api/v1/pc/confirmations/{sc_conf_id}/approve", headers=headers)
        assert sc_exec.status_code == 200
        parsed_out = json.loads(sc_exec.json()["result"]["stdout"])
        assert "cpu_percent" in parsed_out

        # Authorized screenshot requires confirmation, then writes PNG
        shot_req = client.post("/api/v1/pc/automation/screenshot", headers=headers)
        assert shot_req.status_code == 200
        shot_conf_id = shot_req.json()["confirmation"]["id"]
        shot_exec = client.post(f"/api/v1/pc/confirmations/{shot_conf_id}/approve", headers=headers)
        assert shot_exec.status_code == 200
        saved_shot = Path(shot_exec.json()["result"]["path"])
        assert saved_shot.parent == screenshots_dir.resolve()
        assert saved_shot.is_file()

        # Emergency STOP immediately blocks all actions
        stop_res = client.post(
            "/api/v1/pc/emergency-stop",
            json={"reason": "Security drill"},
            headers=headers,
        )
        assert stop_res.status_code == 200
        assert stop_res.json()["emergency_stopped"] is True

        blocked = client.post("/api/v1/pc/apps/open", json={"app_id": "notepad"}, headers=headers)
        assert blocked.status_code == 423
        assert blocked.json()["error"]["code"] == "PC_EMERGENCY_STOPPED"

        # Audit log captured every action including blocks
        logs = client.get("/api/v1/pc/logs?limit=30", headers=headers).json()["logs"]
        statuses = {entry["status"] for entry in logs}
        assert "executed" in statuses
        assert "blocked" in statuses
        assert "blocked_emergency_stop" in statuses

        # Resume restores operations
        resumed = client.post("/api/v1/pc/emergency-resume", headers=headers)
        assert resumed.status_code == 200
        assert resumed.json()["emergency_stopped"] is False


def test_ai_tool_registry_pc_agent_integration(tmp_path: Path) -> None:
    client, sandbox_dir, _ = _make_pc_client(tmp_path)
    with client:
        target = sandbox_dir / "ai_test.txt"
        target.write_text("hello from ai tool test", encoding="utf-8")

        ai_service = client.app.state.ai_service
        tools = ai_service._tools
        assert "pc_get_telemetry" in tools.names
        assert "pc_request_sensitive_action" in tools.names

        with client.app.state.session_factory() as db:
            tel_out = json.loads(tools.execute("pc_get_telemetry", {}, db))
            assert tel_out["cpu"]["logical_cores"] >= 1

            # Sensitive action from AI queues confirmation instead of deleting
            del_out = json.loads(
                tools.execute(
                    "pc_request_sensitive_action",
                    {"action": "delete_file", "target": str(target)},
                    db,
                )
            )
            assert del_out["status"] == "pending_confirmation"
            assert target.exists()
