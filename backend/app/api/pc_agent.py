"""Authenticated local REST API routes for the Phase 7 Windows PC Agent."""

from __future__ import annotations

import asyncio
from typing import Optional

from fastapi import APIRouter, Depends, Header, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.core.exceptions import JarvisError
from app.db.session import get_db
from app.mobile.security import normalize_client_host, verify_secure_transport
from app.pc_agent import automation, telemetry
from app.pc_agent.security import get_or_init_pc_state
from app.pc_agent.service import PCAgentService

router = APIRouter(prefix="/pc", tags=["pc-agent"])


def get_pc_service(request: Request) -> PCAgentService:
    return request.app.state.pc_agent_service


def require_loopback(
    request: Request,
    pc_service: PCAgentService = Depends(get_pc_service),
) -> str:
    if pc_service.settings.is_cloud_mode:
        raise JarvisError(
            "Windows PC session endpoint is disabled in cloud deployment mode.",
            status_code=503,
            error_code="PC_AGENT_LOCAL_ONLY",
        )
    client_host = request.client.host if request.client else None
    return pc_service.security.verify_loopback(client_host)


def _authenticate_pc_request(
    request: Request,
    db: Session,
    x_jarvis_pc_token: Optional[str],
    x_jarvis_device_token: Optional[str],
    pc_service: PCAgentService,
    *,
    require_control: bool,
) -> PCAgentService:
    """Authenticate either localhost desktop token OR HTTPS-verified paired mobile device token."""
    if x_jarvis_device_token:
        verify_secure_transport(request, request.app.state.settings)
        client_ip = normalize_client_host(request.client.host if request.client else None)
        mobile_service = request.app.state.mobile_service
        mobile_service.verify_device_token(
            db,
            x_jarvis_device_token,
            require_monitor=True,
            require_control=require_control,
            client_ip=client_ip,
        )
        return pc_service

    client_host = request.client.host if request.client else None
    pc_service.security.verify_loopback(client_host)
    pc_service.security.verify_token(x_jarvis_pc_token)
    return pc_service


def require_pc_monitor(
    request: Request,
    x_jarvis_pc_token: Optional[str] = Header(default=None, alias="X-Jarvis-PC-Token"),
    x_jarvis_device_token: Optional[str] = Header(default=None, alias="X-Jarvis-Device-Token"),
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(get_pc_service),
) -> PCAgentService:
    if pc_service.settings.is_cloud_mode:
        raise JarvisError(
            "Windows PC Agent endpoints are disabled in cloud deployment mode.",
            status_code=503,
            error_code="PC_AGENT_LOCAL_ONLY",
        )
    return _authenticate_pc_request(
        request,
        db,
        x_jarvis_pc_token,
        x_jarvis_device_token,
        pc_service,
        require_control=False,
    )


def require_pc_auth(
    request: Request,
    x_jarvis_pc_token: Optional[str] = Header(default=None, alias="X-Jarvis-PC-Token"),
    x_jarvis_device_token: Optional[str] = Header(default=None, alias="X-Jarvis-Device-Token"),
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(get_pc_service),
) -> PCAgentService:
    if pc_service.settings.is_cloud_mode:
        raise JarvisError(
            "Windows PC control endpoints are disabled in cloud deployment mode.",
            status_code=503,
            error_code="PC_AGENT_LOCAL_ONLY",
        )
    return _authenticate_pc_request(
        request,
        db,
        x_jarvis_pc_token,
        x_jarvis_device_token,
        pc_service,
        require_control=True,
    )


class EmergencyStopRequest(BaseModel):
    reason: str = Field(default="User triggered Emergency STOP", max_length=300)


class AppActionRequest(BaseModel):
    app_id: str = Field(min_length=1, max_length=64)


class WebsiteRequest(BaseModel):
    url: str = Field(min_length=1, max_length=512)


class GameRequest(BaseModel):
    game_id: str = Field(min_length=1, max_length=64)


class WindowSwitchRequest(BaseModel):
    target: str = Field(min_length=1, max_length=200)


class FileSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=200)
    kind: str = Field(default="all", pattern="^(all|file|files|folder|folders|dir)$")
    directory: Optional[str] = Field(default=None, max_length=400)
    limit: int = Field(default=30, ge=1, le=80)


class FolderCreateRequest(BaseModel):
    path: str = Field(min_length=1, max_length=400)


class DocumentReadRequest(BaseModel):
    path: str = Field(min_length=1, max_length=400)


class FileRenameRequest(BaseModel):
    path: str = Field(min_length=1, max_length=400)
    new_name: str = Field(min_length=1, max_length=200)


class FileDeleteRequest(BaseModel):
    path: str = Field(min_length=1, max_length=400)


class VolumeRequest(BaseModel):
    action: str = Field(pattern="^(up|down|mute)$")
    steps: int = Field(default=2, ge=1, le=10)


class PredefinedPowerShellRequest(BaseModel):
    command_id: str = Field(min_length=1, max_length=64)


class ApprovedScriptRequest(BaseModel):
    script_name: str = Field(min_length=1, max_length=128)


@router.get("/session")
def get_local_session(
    _host: str = Depends(require_loopback),
    pc_service: PCAgentService = Depends(get_pc_service),
) -> dict:
    """Issue the active local PC Agent auth token strictly over loopback + CORS-protected origins."""
    return {
        "token": pc_service.security.token,
        "header": "X-Jarvis-PC-Token",
        "ephemeral": pc_service.security.is_ephemeral_token,
        "transport": "loopback_only",
    }


@router.get("/status")
def get_pc_status(
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    return pc_service.get_status(db)


@router.post("/emergency-stop")
def trigger_emergency_stop(
    payload: EmergencyStopRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.emergency_stop(db, reason=payload.reason, actor="user")


@router.post("/emergency-resume")
def resume_from_emergency_stop(
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.emergency_resume(db, actor="user")


@router.get("/telemetry")
async def get_pc_telemetry(
    include_processes: bool = Query(default=True),
    process_limit: int = Query(default=12, ge=1, le=40),
    db: Session = Depends(get_db),
    _pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    data = await asyncio.to_thread(
        telemetry.collect_telemetry,
        include_processes=include_processes,
        process_limit=process_limit,
    )
    data["emergency_stopped"] = bool(get_or_init_pc_state(db).emergency_stopped)
    return data


@router.get("/processes")
async def get_pc_processes(
    limit: int = Query(default=15, ge=1, le=50),
    sort_by: str = Query(default="cpu", pattern="^(cpu|memory)$"),
    _pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    items = await asyncio.to_thread(telemetry.list_processes, limit=limit, sort_by=sort_by)
    return {"processes": items}


@router.post("/apps/open")
def open_application(
    payload: AppActionRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.open_app(db, payload.app_id, actor="user")


@router.post("/apps/close")
def close_application(
    payload: AppActionRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="close_app",
        category="apps",
        target=payload.app_id,
        summary=f"Terminate running '{payload.app_id}' processes",
        actor="user",
    )


@router.post("/apps/website")
def open_allowed_website(
    payload: WebsiteRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.open_website(db, payload.url, actor="user")


@router.post("/apps/game")
def launch_game(
    payload: GameRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.launch_game(db, payload.game_id, actor="user")


@router.get("/windows")
async def get_windows(
    pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    items = await asyncio.to_thread(pc_service.list_windows)
    return {"windows": items}


@router.post("/windows/switch")
def focus_window(
    payload: WindowSwitchRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.switch_window(db, payload.target, actor="user")


@router.post("/files/search")
def search_files(
    payload: FileSearchRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.search_files(
        db,
        payload.query,
        kind=payload.kind,
        directory=payload.directory,
        limit=payload.limit,
        actor="user",
    )


@router.post("/files/mkdir")
def make_folder(
    payload: FolderCreateRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.create_folder(db, payload.path, actor="user")


@router.post("/files/read")
def read_document(
    payload: DocumentReadRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.read_document(db, payload.path, actor="user")


@router.post("/files/rename")
def request_rename_file(
    payload: FileRenameRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="rename_file",
        category="files",
        target=payload.path,
        params={"new_name": payload.new_name},
        summary=f"Rename file '{payload.path}' to '{payload.new_name}'",
        actor="user",
    )


@router.post("/files/delete")
def request_delete_file(
    payload: FileDeleteRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="delete_file",
        category="files",
        target=payload.path,
        summary=f"Permanently delete file '{payload.path}'",
        actor="user",
    )


@router.post("/automation/volume")
def adjust_volume(
    payload: VolumeRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.control_volume(db, payload.action, steps=payload.steps, actor="user")


@router.post("/automation/powershell")
def request_predefined_powershell(
    payload: PredefinedPowerShellRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="run_predefined_powershell",
        category="automation",
        target=payload.command_id,
        summary=f"Execute predefined PowerShell diagnostic '{payload.command_id}'",
        actor="user",
    )


@router.post("/automation/script")
def request_approved_script(
    payload: ApprovedScriptRequest,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="run_approved_script",
        category="automation",
        target=payload.script_name,
        summary=f"Run approved script '{payload.script_name}'",
        actor="user",
    )


@router.post("/automation/screenshot")
def request_screenshot(
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.request_sensitive_action(
        db,
        action="take_screenshot",
        category="automation",
        target=automation.__name__,
        summary="Capture authorized Windows desktop screenshot",
        actor="user",
    )


@router.get("/confirmations")
def list_confirmations(
    status: str = Query(default="pending", pattern="^(pending|approved|rejected|all)$"),
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    return {"confirmations": pc_service.list_confirmations(db, status_filter=status, limit=limit)}


@router.post("/confirmations/{confirmation_id}/approve")
def approve_confirmation(
    confirmation_id: str,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.approve_confirmation(db, confirmation_id, actor="user")


@router.post("/confirmations/{confirmation_id}/reject")
def reject_confirmation(
    confirmation_id: str,
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_auth),
) -> dict:
    return pc_service.reject_confirmation(db, confirmation_id, actor="user")


@router.get("/logs")
def list_pc_logs(
    limit: int = Query(default=50, ge=1, le=200),
    db: Session = Depends(get_db),
    pc_service: PCAgentService = Depends(require_pc_monitor),
) -> dict:
    return {"logs": pc_service.list_logs(db, limit=limit)}
