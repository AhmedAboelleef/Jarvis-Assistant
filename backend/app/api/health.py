"""Health check API endpoint."""

from datetime import datetime, timezone
import time

from fastapi import APIRouter, Depends, Request
from fastapi.responses import JSONResponse
from pydantic import BaseModel
from sqlalchemy.orm import Session

from app.core.exceptions import DatabaseError
from app.db.session import get_db
from app.services.system_service import check_database_health

router = APIRouter(tags=["Health"])


class DatabaseHealth(BaseModel):
    status: str
    dialect: str
    latency_ms: float


class WebSocketHealth(BaseModel):
    active_connections: int


class HealthResponse(BaseModel):
    status: str
    app_name: str
    version: str
    environment: str
    deployment_mode: str
    uptime_seconds: float
    timestamp: str
    database: DatabaseHealth
    websocket: WebSocketHealth


@router.get("/health", response_model=HealthResponse, summary="Check service health")
def get_health(request: Request, db: Session = Depends(get_db)) -> HealthResponse | JSONResponse:
    """Verify application, database connectivity, and WebSocket runtime state."""
    settings = request.app.state.settings
    started_at: float = request.app.state.started_at
    uptime_seconds = round(time.monotonic() - started_at, 2)
    ws_manager = request.app.state.ws_manager
    deployment_mode = "cloud" if settings.is_cloud_mode else "local"

    try:
        db_health = check_database_health(db)
        payload = HealthResponse(
            status="healthy",
            app_name=settings.app_name,
            version=settings.app_version,
            environment=settings.app_env,
            deployment_mode=deployment_mode,
            uptime_seconds=uptime_seconds,
            timestamp=datetime.now(timezone.utc).isoformat(),
            database=DatabaseHealth(**db_health),
            websocket=WebSocketHealth(active_connections=ws_manager.active_count),
        )
        return payload
    except DatabaseError as exc:
        return JSONResponse(
            status_code=503,
            content={
                "status": "degraded",
                "app_name": settings.app_name,
                "version": settings.app_version,
                "environment": settings.app_env,
                "deployment_mode": deployment_mode,
                "uptime_seconds": uptime_seconds,
                "timestamp": datetime.now(timezone.utc).isoformat(),
                "database": {"status": "disconnected", "error": exc.message},
                "websocket": {"active_connections": ws_manager.active_count},
            },
        )
