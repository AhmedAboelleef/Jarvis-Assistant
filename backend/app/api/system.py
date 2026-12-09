"""System telemetry and persisted operational events API endpoints."""

from datetime import datetime, timezone
import json
import platform
import time
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.services.connection_manager import ConnectionManager
from app.services.system_service import list_system_events, record_system_event

router = APIRouter(prefix="/system", tags=["System"])


class SystemInfoResponse(BaseModel):
    app_name: str
    version: str
    environment: str
    python_version: str
    platform: str
    uptime_seconds: float
    active_ws_clients: int
    timestamp: str


class CreateEventRequest(BaseModel):
    event_type: str = Field(..., min_length=1, max_length=64)
    source: str = Field(default="frontend", min_length=1, max_length=64)
    message: str = Field(..., min_length=1, max_length=1000)
    metadata: Optional[dict[str, Any]] = None


class SystemEventResponse(BaseModel):
    id: int
    event_type: str
    source: str
    message: str
    metadata: Optional[dict[str, Any]] = None
    created_at: str


@router.get("/info", response_model=SystemInfoResponse, summary="Get system runtime metadata")
def get_system_info(request: Request) -> SystemInfoResponse:
    """Return safe runtime environment metadata without exposing secrets."""
    settings = request.app.state.settings
    ws_manager: ConnectionManager = request.app.state.ws_manager
    uptime_seconds = round(time.monotonic() - request.app.state.started_at, 2)

    return SystemInfoResponse(
        app_name=settings.app_name,
        version=settings.app_version,
        environment=settings.app_env,
        python_version=platform.python_version(),
        platform=f"{platform.system()} {platform.release()}",
        uptime_seconds=uptime_seconds,
        active_ws_clients=ws_manager.active_count,
        timestamp=datetime.now(timezone.utc).isoformat(),
    )


@router.get("/events", response_model=list[SystemEventResponse], summary="List recent system events")
def get_system_events(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
) -> list[SystemEventResponse]:
    """Retrieve persisted system events from SQLite."""
    events = list_system_events(db, limit=limit)
    return [
        SystemEventResponse(
            id=event.id,
            event_type=event.event_type,
            source=event.source,
            message=event.message,
            metadata=json.loads(event.metadata_json) if event.metadata_json else None,
            created_at=event.created_at.isoformat(),
        )
        for event in events
    ]


@router.post("/events", response_model=SystemEventResponse, status_code=201, summary="Record a system event")
async def create_system_event(
    payload: CreateEventRequest,
    request: Request,
    db: Session = Depends(get_db),
) -> SystemEventResponse:
    """Persist a system event to SQLite and broadcast it over WebSocket."""
    event = record_system_event(
        db=db,
        event_type=payload.event_type.strip(),
        source=payload.source.strip(),
        message=payload.message.strip(),
        metadata=payload.metadata,
    )
    response = SystemEventResponse(
        id=event.id,
        event_type=event.event_type,
        source=event.source,
        message=event.message,
        metadata=json.loads(event.metadata_json) if event.metadata_json else None,
        created_at=event.created_at.isoformat(),
    )

    ws_manager: ConnectionManager = request.app.state.ws_manager
    await ws_manager.broadcast_json(
        ws_manager.build_event("system.event", response.model_dump())
    )
    return response
