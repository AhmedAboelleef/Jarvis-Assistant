"""Mobile Companion REST API routes: pairing, HTTPS validation, and device authorization."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Header, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.mobile.security import is_loopback_request, normalize_client_host, verify_secure_transport
from app.mobile.service import MobileCompanionService
from app.pc_agent.security import PCAgentSecurity

router = APIRouter(prefix="/mobile", tags=["mobile-companion"])


def get_mobile_service(request: Request) -> MobileCompanionService:
    return request.app.state.mobile_service


def require_desktop_admin(request: Request) -> None:
    """Ensure pairing code issuance and device revocation happen locally on the desktop host."""
    pc_security: PCAgentSecurity = request.app.state.pc_agent_service.security
    client_host = request.client.host if request.client else None
    pc_security.verify_loopback(client_host)


class PairInitiateRequest(BaseModel):
    label: Optional[str] = Field(default="Android Device", max_length=120)
    can_monitor_pc: bool = True
    can_control_pc: bool = True


class PairCompleteRequest(BaseModel):
    pairing_code: str = Field(min_length=6, max_length=20)
    device_name: str = Field(default="Android PWA", min_length=1, max_length=120)
    platform: str = Field(default="android_pwa", max_length=32)


class DeviceUpdateRequest(BaseModel):
    can_monitor_pc: Optional[bool] = None
    can_control_pc: Optional[bool] = None
    revoked: Optional[bool] = None


@router.get("/info")
def get_mobile_transport_info(
    request: Request,
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    """Return transport mode, HTTPS enforcement status, and Capacitor compatibility metadata."""
    settings = request.app.state.settings
    is_local = is_loopback_request(request)
    proto = (request.headers.get("x-forwarded-proto") or request.url.scheme or "http").split(",")[0].strip().lower()
    return {
        "require_https_remote": bool(settings.mobile_require_https_remote),
        "request_is_loopback": is_local,
        "request_protocol": proto,
        "secure_transport_ok": is_local or proto == "https" or not settings.mobile_require_https_remote,
        "public_base_url": settings.mobile_public_base_url.strip() or None,
        "pwa_manifest_path": "/manifest.webmanifest",
        "capacitor_compatible": True,
    }


@router.post("/pair/initiate")
def initiate_device_pairing(
    payload: PairInitiateRequest,
    _admin: None = Depends(require_desktop_admin),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    """Create a short-lived one-time pairing code from the desktop host."""
    return mobile_service.initiate_pairing(
        db,
        label=payload.label,
        can_monitor_pc=payload.can_monitor_pc,
        can_control_pc=payload.can_control_pc,
    )


@router.post("/pair/complete")
def complete_device_pairing(
    payload: PairCompleteRequest,
    request: Request,
    user_agent: Optional[str] = Header(default=None),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    """Redeem a pairing code over HTTPS (or localhost) to obtain a persistent device token."""
    verify_secure_transport(request, request.app.state.settings)
    client_ip = normalize_client_host(request.client.host if request.client else None)
    return mobile_service.complete_pairing(
        db,
        pairing_code=payload.pairing_code,
        device_name=payload.device_name,
        platform=payload.platform,
        user_agent=user_agent,
        client_ip=client_ip,
    )


@router.get("/me")
def get_paired_device_profile(
    request: Request,
    x_jarvis_device_token: Optional[str] = Header(default=None, alias="X-Jarvis-Device-Token"),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    """Verify the mobile client's device token and return its authorized permissions."""
    verify_secure_transport(request, request.app.state.settings)
    client_ip = normalize_client_host(request.client.host if request.client else None)
    device = mobile_service.verify_device_token(db, x_jarvis_device_token, client_ip=client_ip)
    return {"authorized": True, "device": mobile_service.serialize_device(device)}


@router.get("/devices")
def list_paired_devices(
    _admin: None = Depends(require_desktop_admin),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    return {"devices": mobile_service.list_devices(db)}


@router.patch("/devices/{device_id}")
def update_paired_device(
    device_id: str,
    payload: DeviceUpdateRequest,
    _admin: None = Depends(require_desktop_admin),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    return mobile_service.update_device(
        db,
        device_id,
        can_monitor_pc=payload.can_monitor_pc,
        can_control_pc=payload.can_control_pc,
        revoked=payload.revoked,
    )


@router.delete("/devices/{device_id}")
def delete_paired_device(
    device_id: str,
    _admin: None = Depends(require_desktop_admin),
    db: Session = Depends(get_db),
    mobile_service: MobileCompanionService = Depends(get_mobile_service),
) -> dict:
    mobile_service.delete_device(db, device_id)
    return {"deleted": True, "device_id": device_id}
