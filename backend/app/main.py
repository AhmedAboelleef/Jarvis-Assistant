"""FastAPI application entrypoint and factory."""

import asyncio
from contextlib import asynccontextmanager
import logging
import time
from typing import Optional

from fastapi import FastAPI
from fastapi.middleware.cors import CORSMiddleware

from app.ai.service import AIService
from app.api.health import router as health_router
from app.api.router import api_router
from app.automation.service import AutomationEngineService
from app.core.config import Settings, get_settings
from app.core.exceptions import register_exception_handlers
from app.core.logging import setup_logging
from app.db.session import create_db_engine, create_session_factory, init_db
from app.memory.service import MemoryService
from app.mobile.service import MobileCompanionService
from app.pc_agent.service import PCAgentService
from app.services.connection_manager import ConnectionManager
from app.services.system_service import record_system_event
from app.voice.service import VoiceService
from app.web_intelligence.service import WebIntelligenceService
from app.whatsapp.service import WhatsAppService


def create_app(settings_override: Optional[Settings] = None) -> FastAPI:
    """Build and configure the FastAPI application instance."""
    settings = settings_override or get_settings()
    logger = setup_logging(
        log_level=settings.log_level,
        log_file=settings.resolved_log_file,
    )

    engine = create_db_engine(settings.resolved_database_url)
    session_factory = create_session_factory(engine)
    ws_manager = ConnectionManager()
    memory_service = MemoryService(settings, session_factory=session_factory)
    pc_agent_service = PCAgentService(settings)
    mobile_service = MobileCompanionService(settings)
    whatsapp_service = WhatsAppService(settings, pc_agent_service=pc_agent_service)
    automation_service = AutomationEngineService(settings)
    web_service = WebIntelligenceService(settings)
    ai_service = AIService(
        settings,
        memory_service=memory_service,
        pc_agent_service=pc_agent_service,
        whatsapp_service=whatsapp_service,
        automation_service=automation_service,
        web_service=web_service,
    )
    web_service.bind_ai_service(ai_service)
    whatsapp_service.bind_dependencies(ai_service=ai_service)
    automation_service.bind_dependencies(
        session_factory=session_factory,
        ai_service=ai_service,
        pc_agent_service=pc_agent_service,
        whatsapp_service=whatsapp_service,
        ws_manager=ws_manager,
    )
    voice_service = VoiceService(settings, ai_service=ai_service)

    @asynccontextmanager
    async def lifespan(application: FastAPI):
        application.state.started_at = time.monotonic()
        init_db(engine)
        db = session_factory()
        try:
            ai_service.get_or_init_config(db)
            memory_service.get_or_init_settings(db)
            voice_service.get_or_init_settings(db)
            pc_agent_service.get_or_init_state(db)
            whatsapp_service.sync_env_contacts(db)
            web_service.get_or_init_config(db)
            record_system_event(
                db=db,
                event_type="system.startup",
                source="backend",
                message=f"{settings.app_name} v{settings.app_version} started ({settings.app_env})",
            )
        finally:
            db.close()

        scheduler_task: Optional[asyncio.Task[None]] = None
        if settings.resolved_background_workers_enabled:
            scheduler_task = asyncio.create_task(
                whatsapp_service.run_scheduler_loop(session_factory, poll_seconds=15.0)
            )
            await automation_service.start(session_factory)
        else:
            logger.info("Background workers disabled in this process (ENABLE_BACKGROUND_WORKERS=false)")

        logger.info(
            "%s backend started on http://%s:%s (env=%s, mode=%s)",
            settings.app_name,
            settings.resolved_host,
            settings.resolved_port,
            settings.app_env,
            "cloud" if settings.is_cloud_mode else "local",
        )
        try:
            yield
        finally:
            await automation_service.stop()
            if scheduler_task is not None:
                scheduler_task.cancel()
                await asyncio.gather(scheduler_task, return_exceptions=True)
            await voice_service.close()
            engine.dispose()
            logger.info("%s backend shut down cleanly", settings.app_name)

    app = FastAPI(
        title=f"{settings.app_name} API",
        version=settings.app_version,
        debug=settings.resolved_debug,
        lifespan=lifespan,
    )

    app.state.settings = settings
    app.state.db_engine = engine
    app.state.session_factory = session_factory
    app.state.ws_manager = ws_manager
    app.state.memory_service = memory_service
    app.state.pc_agent_service = pc_agent_service
    app.state.mobile_service = mobile_service
    app.state.whatsapp_service = whatsapp_service
    app.state.automation_service = automation_service
    app.state.web_service = web_service
    app.state.ai_service = ai_service
    app.state.voice_service = voice_service
    app.state.started_at = time.monotonic()

    app.add_middleware(
        CORSMiddleware,
        allow_origins=settings.validated_cors_origins,
        allow_credentials=True,
        allow_methods=["*"],
        allow_headers=["*"],
    )

    register_exception_handlers(app)
    app.include_router(api_router)
    # Root /health alias for infrastructure health probes
    app.include_router(health_router, include_in_schema=False)

    return app


app = create_app()
