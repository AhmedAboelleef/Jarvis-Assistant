"""Transport security (HTTPS for remote connections) and cryptographic hashing helpers."""

from __future__ import annotations

import hashlib
import re
from typing import Optional

from fastapi import Request

from app.core.config import Settings
from app.core.exceptions import JarvisError
from app.pc_agent.security import ALLOWED_LOOPBACK_HOSTS


def normalize_client_host(raw_host: Optional[str]) -> str:
    host = (raw_host or "").strip().lower()
    if host.startswith("::ffff:"):
        host = host[7:]
    return host


def is_loopback_request(request: Request) -> bool:
    """Return True when the request originates directly from localhost/loopback."""
    client_host = normalize_client_host(request.client.host if request.client else None)
    # If forwarded through a reverse proxy from a non-local IP, treat as remote
    forwarded_for = (request.headers.get("x-forwarded-for") or "").strip()
    if forwarded_for:
        first_hop = normalize_client_host(forwarded_for.split(",")[0])
        if first_hop and first_hop not in ALLOWED_LOOPBACK_HOSTS:
            return False
    return client_host in ALLOWED_LOOPBACK_HOSTS


def verify_secure_transport(request: Request, settings: Settings) -> bool:
    """Require HTTPS (or TLS reverse proxy) for remote non-loopback communication."""
    if is_loopback_request(request):
        return False  # local loopback

    if not settings.mobile_require_https_remote:
        return True

    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "").split(",")[0].strip().lower()
    if proto != "https":
        raise JarvisError(
            "HTTPS is required for remote Mobile Companion communication.",
            status_code=403,
            error_code="MOBILE_HTTPS_REQUIRED",
        )
    return True


def hash_secret(raw: str) -> str:
    """Hash pairing codes and device tokens with SHA-256 before persistence."""
    return hashlib.sha256(raw.encode("utf-8")).hexdigest()


def normalize_pairing_code(raw: str) -> str:
    """Normalize pairing code to uppercase alphanumeric characters."""
    cleaned = re.sub(r"[^A-Za-z0-9]", "", (raw or "").strip()).upper()
    if len(cleaned) < 6 or len(cleaned) > 16:
        raise JarvisError(
            "Pairing code format is invalid.",
            status_code=400,
            error_code="MOBILE_INVALID_PAIRING_CODE",
        )
    return cleaned
