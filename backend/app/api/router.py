"""Central API router aggregating v1 REST endpoints and WebSocket routes."""

from fastapi import APIRouter

from app.api.ai import router as ai_router
from app.api.automation import router as automation_router
from app.api.health import router as health_router
from app.api.memory import router as memory_router
from app.api.mobile import router as mobile_router
from app.api.pc_agent import router as pc_agent_router
from app.api.system import router as system_router
from app.api.voice import router as voice_router
from app.api.web_intelligence import router as web_router
from app.api.whatsapp import router as whatsapp_router
from app.api.ws import router as ws_router

api_router = APIRouter()
api_router.include_router(health_router, prefix="/api/v1")
api_router.include_router(system_router, prefix="/api/v1")
api_router.include_router(ai_router, prefix="/api/v1")
api_router.include_router(memory_router, prefix="/api/v1")
api_router.include_router(voice_router, prefix="/api/v1")
api_router.include_router(pc_agent_router, prefix="/api/v1")
api_router.include_router(whatsapp_router, prefix="/api/v1")
api_router.include_router(mobile_router, prefix="/api/v1")
api_router.include_router(automation_router, prefix="/api/v1")
api_router.include_router(web_router, prefix="/api/v1")
api_router.include_router(ws_router)
