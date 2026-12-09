"""Security, Meta webhook signature verification, phone number allowlisting, and 24h policy helpers."""

from __future__ import annotations

import hashlib
import hmac
import re
from datetime import datetime, timedelta, timezone
from typing import Optional

from sqlalchemy.orm import Session

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.db.models import WhatsAppContact

WINDOW_24H = timedelta(hours=24)


def ensure_utc(dt: datetime) -> datetime:
    """Normalize SQLite naive/aware datetimes to timezone-aware UTC."""
    if dt.tzinfo is None:
        return dt.replace(tzinfo=timezone.utc)
    return dt.astimezone(timezone.utc)


def normalize_phone_number(raw: str) -> str:
    """Normalize a phone number / WhatsApp ID to canonical E.164 digits without '+'."""
    digits = re.sub(r"\D+", "", (raw or "").strip())
    if digits.startswith("00"):
        digits = digits[2:]
    if len(digits) < 8 or len(digits) > 15:
        raise JarvisError(
            "Phone number must contain 8 to 15 E.164 digits (e.g. 201001234567).",
            status_code=400,
            error_code="WHATSAPP_INVALID_PHONE_NUMBER",
        )
    return digits


def env_allowed_numbers(settings: Settings) -> set[str]:
    """Parse normalized approved E.164 numbers from WHATSAPP_ALLOWED_NUMBERS."""
    result: set[str] = set()
    for part in settings.whatsapp_allowed_numbers.split(","):
        cleaned = re.sub(r"\D+", "", part.strip())
        if cleaned.startswith("00"):
            cleaned = cleaned[2:]
        if 8 <= len(cleaned) <= 15:
            result.add(cleaned)
    return result


def is_number_approved(db: Session, wa_id: str, settings: Settings) -> bool:
    """Check whether wa_id is explicitly approved via .env allowlist or DB contact record."""
    if wa_id in env_allowed_numbers(settings):
        return True
    contact = db.query(WhatsAppContact).filter(WhatsAppContact.wa_id == wa_id).first()
    return bool(contact and contact.approved)


def verify_webhook_challenge(
    *,
    mode: Optional[str],
    verify_token: Optional[str],
    challenge: Optional[str],
    settings: Settings,
) -> str:
    """Validate Meta webhook subscription handshake (GET /webhook)."""
    configured_token = settings.whatsapp_verify_token.strip()
    if not configured_token:
        raise JarvisError(
            "WHATSAPP_VERIFY_TOKEN is not configured in .env.",
            status_code=503,
            error_code="WHATSAPP_VERIFY_TOKEN_MISSING",
        )
    if mode != "subscribe" or not verify_token or challenge is None:
        raise JarvisError(
            "Invalid Meta webhook verification parameters.",
            status_code=403,
            error_code="WHATSAPP_WEBHOOK_VERIFICATION_FAILED",
        )
    if not hmac.compare_digest(verify_token.strip(), configured_token):
        raise JarvisError(
            "Webhook verification token mismatch.",
            status_code=403,
            error_code="WHATSAPP_WEBHOOK_VERIFICATION_FAILED",
        )
    return challenge


def verify_webhook_signature(
    *,
    raw_body: bytes,
    signature_header: Optional[str],
    settings: Settings,
) -> None:
    """Verify Meta X-Hub-Signature-256 HMAC-SHA256 payload signature in constant time."""
    app_secret = settings.whatsapp_app_secret.strip()
    if not app_secret:
        raise JarvisError(
            "WHATSAPP_APP_SECRET is not configured in .env; refusing unverified webhook payload.",
            status_code=503,
            error_code="WHATSAPP_APP_SECRET_MISSING",
        )
    header = (signature_header or "").strip()
    if not header.startswith("sha256="):
        raise JarvisError(
            "Missing or malformed X-Hub-Signature-256 header.",
            status_code=401,
            error_code="WHATSAPP_INVALID_SIGNATURE",
        )

    expected_hex = hmac.new(
        app_secret.encode("utf-8"),
        raw_body,
        hashlib.sha256,
    ).hexdigest()
    provided_hex = header[len("sha256=") :]
    if not hmac.compare_digest(provided_hex.lower(), expected_hex.lower()):
        raise JarvisError(
            "Webhook HMAC signature verification failed.",
            status_code=401,
            error_code="WHATSAPP_INVALID_SIGNATURE",
        )


def is_within_24h_window(
    contact: Optional[WhatsAppContact],
    now: Optional[datetime] = None,
) -> bool:
    """Enforce Meta WhatsApp Cloud API 24-hour customer service window for free-form text."""
    if contact is None or contact.last_inbound_at is None:
        return False
    current = ensure_utc(now or datetime.now(timezone.utc))
    last_in = ensure_utc(contact.last_inbound_at)
    return (current - last_in) <= WINDOW_24H
