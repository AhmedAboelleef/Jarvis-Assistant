"""Mobile companion pairing, device token authorization, and revocation service."""

from __future__ import annotations

from datetime import datetime, timedelta, timezone
import secrets
from typing import Any, Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import MobilePairingCode, PairedDevice
from app.mobile.security import hash_secret, normalize_pairing_code
from app.services.system_service import record_system_event
from app.whatsapp.security import ensure_utc

PAIRING_ALPHABET = "23456789ABCDEFGHJKLMNPQRSTUVWXYZ"


class MobileCompanionService:
    """Manages one-time pairing codes and long-lived hashed mobile device credentials."""

    def __init__(self, settings: Settings) -> None:
        self._settings = settings

    def initiate_pairing(
        self,
        db: Session,
        *,
        label: Optional[str] = None,
        can_monitor_pc: bool = True,
        can_control_pc: bool = True,
    ) -> dict[str, Any]:
        """Generate a short-lived one-time pairing code (stored hashed)."""
        raw_chars = "".join(secrets.choice(PAIRING_ALPHABET) for _ in range(8))
        display_code = f"{raw_chars[:4]}-{raw_chars[4:]}"
        ttl = max(60, min(self._settings.mobile_pairing_ttl_seconds, 1800))
        now = datetime.now(timezone.utc)
        expires_at = now + timedelta(seconds=ttl)

        row = MobilePairingCode(
            code_hash=hash_secret(raw_chars),
            label=label.strip()[:120] if label else None,
            can_monitor_pc=bool(can_monitor_pc),
            can_control_pc=bool(can_control_pc),
            expires_at=expires_at,
        )
        db.add(row)
        db.commit()
        db.refresh(row)

        record_system_event(
            db,
            event_type="mobile.pairing.initiated",
            source="mobile",
            message=f"Generated one-time Android pairing code (expires in {ttl}s)",
        )

        public_url = self._settings.mobile_public_base_url.strip().rstrip("/")
        pairing_url = f"{public_url}/?pair={display_code}" if public_url else None
        return {
            "pairing_id": row.id,
            "pairing_code": display_code,
            "expires_at": expires_at.isoformat(),
            "ttl_seconds": ttl,
            "can_monitor_pc": row.can_monitor_pc,
            "can_control_pc": row.can_control_pc,
            "pairing_url": pairing_url,
        }

    def complete_pairing(
        self,
        db: Session,
        *,
        pairing_code: str,
        device_name: str,
        platform: str = "android_pwa",
        user_agent: Optional[str] = None,
        client_ip: Optional[str] = None,
    ) -> dict[str, Any]:
        """Redeem a valid one-time pairing code and issue an authorized device token."""
        normalized_code = normalize_pairing_code(pairing_code)
        code_hash = hash_secret(normalized_code)
        now = datetime.now(timezone.utc)

        code_row = (
            db.query(MobilePairingCode)
            .filter(MobilePairingCode.code_hash == code_hash)
            .first()
        )
        if code_row is None or code_row.used_at is not None:
            raise JarvisError(
                "Invalid or already used mobile pairing code.",
                status_code=401,
                error_code="MOBILE_PAIRING_INVALID",
            )
        if ensure_utc(code_row.expires_at) < now:
            raise JarvisError(
                "Mobile pairing code has expired. Generate a fresh code on desktop.",
                status_code=401,
                error_code="MOBILE_PAIRING_EXPIRED",
            )

        code_row.used_at = now

        raw_token = f"jmob_{secrets.token_urlsafe(32)}"
        clean_name = device_name.strip()[:120] or (code_row.label or "Android Companion")
        device = PairedDevice(
            device_name=clean_name,
            platform=(platform or "android_pwa").strip()[:32],
            user_agent=(user_agent or "")[:256] or None,
            token_hash=hash_secret(raw_token),
            token_prefix=raw_token[:12],
            can_monitor_pc=bool(code_row.can_monitor_pc),
            can_control_pc=bool(code_row.can_control_pc),
            revoked=False,
            last_ip=(client_ip or "")[:64] or None,
            last_seen_at=now,
        )
        db.add(device)
        db.commit()
        db.refresh(device)

        record_system_event(
            db,
            event_type="mobile.device.paired",
            source="mobile",
            message=f"Paired mobile device '{device.device_name}' ({device.platform})",
        )

        return {
            "device": self.serialize_device(device),
            "device_token": raw_token,
            "header": "X-Jarvis-Device-Token",
        }

    def verify_device_token(
        self,
        db: Session,
        raw_token: Optional[str],
        *,
        require_monitor: bool = False,
        require_control: bool = False,
        client_ip: Optional[str] = None,
    ) -> PairedDevice:
        """Authenticate an Android/mobile companion token and check its permissions."""
        candidate = (raw_token or "").strip()
        if not candidate:
            raise JarvisError(
                "Mobile device authentication token required.",
                status_code=401,
                error_code="MOBILE_AUTH_REQUIRED",
            )

        token_hash = hash_secret(candidate)
        device = db.query(PairedDevice).filter(PairedDevice.token_hash == token_hash).first()
        if device is None:
            raise JarvisError(
                "Unrecognized mobile device token.",
                status_code=401,
                error_code="MOBILE_AUTH_INVALID",
            )
        if device.revoked:
            raise JarvisError(
                "This mobile device authorization has been revoked by the host.",
                status_code=403,
                error_code="MOBILE_DEVICE_REVOKED",
            )
        if require_monitor and not device.can_monitor_pc:
            raise JarvisError(
                "This mobile device is not authorized for PC monitoring.",
                status_code=403,
                error_code="MOBILE_MONITOR_FORBIDDEN",
            )
        if require_control and not device.can_control_pc:
            raise JarvisError(
                "This mobile device is not authorized for remote PC control actions.",
                status_code=403,
                error_code="MOBILE_CONTROL_FORBIDDEN",
            )

        device.last_seen_at = datetime.now(timezone.utc)
        if client_ip:
            device.last_ip = client_ip[:64]
        db.commit()
        return device

    def list_devices(self, db: Session) -> list[dict[str, Any]]:
        rows = db.query(PairedDevice).order_by(PairedDevice.created_at.desc()).all()
        return [self.serialize_device(row) for row in rows]

    def update_device(
        self,
        db: Session,
        device_id: str,
        *,
        can_monitor_pc: Optional[bool] = None,
        can_control_pc: Optional[bool] = None,
        revoked: Optional[bool] = None,
    ) -> dict[str, Any]:
        row = db.query(PairedDevice).filter(PairedDevice.id == device_id).first()
        if row is None:
            raise JarvisError("Paired device not found.", status_code=404, error_code="MOBILE_DEVICE_NOT_FOUND")
        if can_monitor_pc is not None:
            row.can_monitor_pc = bool(can_monitor_pc)
        if can_control_pc is not None:
            row.can_control_pc = bool(can_control_pc)
        if revoked is not None:
            row.revoked = bool(revoked)
        db.commit()
        db.refresh(row)
        record_system_event(
            db,
            event_type="mobile.device.updated",
            source="mobile",
            message=f"Updated device '{row.device_name}' (monitor={row.can_monitor_pc}, control={row.can_control_pc}, revoked={row.revoked})",
        )
        return self.serialize_device(row)

    def delete_device(self, db: Session, device_id: str) -> None:
        row = db.query(PairedDevice).filter(PairedDevice.id == device_id).first()
        if row is None:
            raise JarvisError("Paired device not found.", status_code=404, error_code="MOBILE_DEVICE_NOT_FOUND")
        name = row.device_name
        db.delete(row)
        db.commit()
        record_system_event(
            db,
            event_type="mobile.device.removed",
            source="mobile",
            message=f"Removed paired device '{name}'",
        )

    @staticmethod
    def serialize_device(item: PairedDevice) -> dict[str, Any]:
        return {
            "id": item.id,
            "device_name": item.device_name,
            "platform": item.platform,
            "token_prefix": item.token_prefix,
            "can_monitor_pc": bool(item.can_monitor_pc),
            "can_control_pc": bool(item.can_control_pc),
            "revoked": bool(item.revoked),
            "last_ip": item.last_ip,
            "last_seen_at": ensure_utc(item.last_seen_at).isoformat() if item.last_seen_at else None,
            "created_at": ensure_utc(item.created_at).isoformat(),
        }
