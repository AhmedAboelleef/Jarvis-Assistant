"""Comprehensive tests for Phase 9: Mobile Companion pairing, HTTPS guard, device auth, and shared PC endpoints."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
from pathlib import Path

from fastapi.testclient import TestClient
import psutil

from app.core.config import Settings
from app.db.models import MobilePairingCode, PairedDevice
from app.main import create_app


def _make_mobile_client(tmp_path: Path) -> TestClient:
    db_file = tmp_path / "mobile_test.db"
    log_file = tmp_path / "mobile_test.log"
    settings = Settings(
        APP_NAME="JARVIS-Mobile-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173,https://jarvis.example.com",
        MOBILE_REQUIRE_HTTPS_REMOTE=True,
        MOBILE_PAIRING_TTL_SECONDS=300,
        MOBILE_PUBLIC_BASE_URL="https://jarvis.example.com",
    )
    app = create_app(settings_override=settings)
    return TestClient(app)


def test_mobile_https_enforcement_pairing_and_pc_auth_isolation(tmp_path: Path) -> None:
    client = _make_mobile_client(tmp_path)
    with client:
        # 1. Initiate one-time pairing code from desktop host (loopback)
        init_res = client.post(
            "/api/v1/mobile/pair/initiate",
            json={"label": "Pixel 9", "can_monitor_pc": True, "can_control_pc": False},
        )
        assert init_res.status_code == 200
        init_data = init_res.json()
        code = init_data["pairing_code"]
        assert len(code.replace("-", "")) == 8
        assert init_data["pairing_url"] == f"https://jarvis.example.com/?pair={code}"

        # Raw code must NEVER be stored in SQLite (hashed only)
        with client.app.state.session_factory() as db:
            code_row = db.query(MobilePairingCode).filter(MobilePairingCode.id == init_data["pairing_id"]).first()
            assert code_row is not None
            assert code_row.code_hash != code.replace("-", "")

        # 2. Remote client over plaintext HTTP is rejected by HTTPS enforcement
        remote_http = {"X-Forwarded-For": "203.0.113.25", "X-Forwarded-Proto": "http"}
        insecure_pair = client.post(
            "/api/v1/mobile/pair/complete",
            json={"pairing_code": code, "device_name": "Pixel 9", "platform": "android_pwa"},
            headers=remote_http,
        )
        assert insecure_pair.status_code == 403
        assert insecure_pair.json()["error"]["code"] == "MOBILE_HTTPS_REQUIRED"

        # 3. Remote client over HTTPS completes pairing cleanly
        remote_https = {"X-Forwarded-For": "203.0.113.25", "X-Forwarded-Proto": "https"}
        pair_ok = client.post(
            "/api/v1/mobile/pair/complete",
            json={"pairing_code": code, "device_name": "Pixel 9", "platform": "android_pwa"},
            headers=remote_https,
        )
        assert pair_ok.status_code == 200
        paired_payload = pair_ok.json()
        device_id = paired_payload["device"]["id"]
        device_token = paired_payload["device_token"]
        assert device_token.startswith("jmob_")

        # Raw token must NEVER be stored or exposed via /devices
        with client.app.state.session_factory() as db:
            dev_row = db.query(PairedDevice).filter(PairedDevice.id == device_id).first()
            assert dev_row is not None
            assert dev_row.token_hash != device_token

        dev_list = client.get("/api/v1/mobile/devices")
        assert dev_list.status_code == 200
        assert device_token not in dev_list.text

        # 4. Pairing code is strictly single-use
        reuse = client.post(
            "/api/v1/mobile/pair/complete",
            json={"pairing_code": code, "device_name": "Clone"},
            headers=remote_https,
        )
        assert reuse.status_code == 401
        assert reuse.json()["error"]["code"] == "MOBILE_PAIRING_INVALID"

        # 5. Unauthenticated PC endpoints remain closed to remote and local callers
        assert client.get("/api/v1/pc/telemetry", headers=remote_https).status_code in {401, 403}
        assert client.post("/api/v1/pc/apps/open", json={"app_id": "notepad"}, headers=remote_https).status_code in {401, 403}

        # 6. Authorized device with can_monitor_pc=True, can_control_pc=False:
        #    - Telemetry allowed over HTTPS
        #    - PC control denied (403 MOBILE_CONTROL_FORBIDDEN)
        #    - Plaintext HTTP telemetry rejected even with valid device token!
        bad_proto_tele = client.get(
            "/api/v1/pc/telemetry",
            headers={**remote_http, "X-Jarvis-Device-Token": device_token},
        )
        assert bad_proto_tele.status_code == 403
        assert bad_proto_tele.json()["error"]["code"] == "MOBILE_HTTPS_REQUIRED"

        ok_tele = client.get(
            "/api/v1/pc/telemetry",
            headers={**remote_https, "X-Jarvis-Device-Token": device_token},
        )
        assert ok_tele.status_code == 200
        assert ok_tele.json()["cpu"]["logical_cores"] >= 1

        denied_ctrl = client.post(
            "/api/v1/pc/apps/open",
            json={"app_id": "notepad"},
            headers={**remote_https, "X-Jarvis-Device-Token": device_token},
        )
        assert denied_ctrl.status_code == 403
        assert denied_ctrl.json()["error"]["code"] == "MOBILE_CONTROL_FORBIDDEN"

        # 7. Desktop grants control -> mobile executes allowlisted safe app cleanly
        grant = client.patch(
            f"/api/v1/mobile/devices/{device_id}",
            json={"can_control_pc": True},
        )
        assert grant.status_code == 200
        assert grant.json()["can_control_pc"] is True

        allowed_ctrl = client.post(
            "/api/v1/pc/apps/open",
            json={"app_id": "notepad"},
            headers={**remote_https, "X-Jarvis-Device-Token": device_token},
        )
        assert allowed_ctrl.status_code == 200
        launched_pid = allowed_ctrl.json()["pid"]
        if psutil.pid_exists(launched_pid):
            try:
                psutil.Process(launched_pid).terminate()
            except psutil.Error:
                pass

        # 8. Revoking device immediately invalidates access
        revoke = client.patch(
            f"/api/v1/mobile/devices/{device_id}",
            json={"revoked": True},
        )
        assert revoke.status_code == 200
        revoked_tele = client.get(
            "/api/v1/pc/telemetry",
            headers={**remote_https, "X-Jarvis-Device-Token": device_token},
        )
        assert revoked_tele.status_code == 403
        assert revoked_tele.json()["error"]["code"] == "MOBILE_DEVICE_REVOKED"


def test_expired_pairing_code_and_shared_db_access(tmp_path: Path) -> None:
    client = _make_mobile_client(tmp_path)
    with client:
        init_res = client.post("/api/v1/mobile/pair/initiate", json={"label": "Expired Test"})
        code = init_res.json()["pairing_code"]

        with client.app.state.session_factory() as db:
            row = db.query(MobilePairingCode).filter(MobilePairingCode.id == init_res.json()["pairing_id"]).first()
            row.expires_at = datetime.now(timezone.utc) - timedelta(seconds=10)
            db.commit()

        expired = client.post(
            "/api/v1/mobile/pair/complete",
            json={"pairing_code": code, "device_name": "Late Phone"},
        )
        assert expired.status_code == 401
        assert expired.json()["error"]["code"] == "MOBILE_PAIRING_EXPIRED"

        # Verify shared database conversation + memory endpoints work over same backend
        mem_save = client.post(
            "/api/v1/memory",
            json={"category": "fact", "content": "Shared across desktop and Android PWA"},
        )
        assert mem_save.status_code == 201
        mem_list = client.get("/api/v1/memory")
        assert mem_list.status_code == 200
        assert any("Shared across desktop and Android PWA" in item["content"] for item in mem_list.json())
