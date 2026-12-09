"""REST API endpoints for Phase 11 Web Intelligence (search, webpage summarization, research, config)."""

from __future__ import annotations

from typing import Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.web_intelligence.service import WebIntelligenceService

router = APIRouter(prefix="/web", tags=["web-intelligence"])


def get_web_service(request: Request) -> WebIntelligenceService:
    return request.app.state.web_service


class WebConfigUpdateRequest(BaseModel):
    active_provider: Optional[str] = Field(default=None, max_length=32)
    fallback_enabled: Optional[bool] = None
    fallback_providers: Optional[list[str]] = None
    max_results: Optional[int] = Field(default=None, ge=1, le=10)


class WebSearchRequest(BaseModel):
    query: str = Field(min_length=1, max_length=500)
    freshness: str = Field(default="all", pattern="^(all|day|week|month|year)$")
    max_results: Optional[int] = Field(default=None, ge=1, le=10)
    provider: Optional[str] = Field(default=None, max_length=32)


class WebpageSummarizeRequest(BaseModel):
    url: str = Field(min_length=8, max_length=1024)


class WebResearchRequest(BaseModel):
    question: str = Field(min_length=2, max_length=1000)
    freshness: str = Field(default="week", pattern="^(all|day|week|month|year)$")
    max_results: int = Field(default=5, ge=1, le=10)
    fetch_top_pages: int = Field(default=1, ge=0, le=3)


@router.get("/status")
def get_web_intelligence_status(
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    return service.get_status(db)


@router.put("/config")
def update_web_intelligence_config(
    payload: WebConfigUpdateRequest,
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    service.update_config(
        db,
        active_provider=payload.active_provider,
        fallback_enabled=payload.fallback_enabled,
        fallback_providers=payload.fallback_providers,
        max_results=payload.max_results,
    )
    return service.get_status(db)


@router.post("/search")
async def search_web(
    payload: WebSearchRequest,
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    return await service.search(
        db,
        query=payload.query,
        freshness=payload.freshness,
        max_results=payload.max_results,
        provider_override=payload.provider,
    )


@router.post("/summarize")
async def summarize_webpage(
    payload: WebpageSummarizeRequest,
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    return await service.summarize_webpage(db, url=payload.url)


@router.post("/research")
async def research_question(
    payload: WebResearchRequest,
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    return await service.research_question(
        db,
        question=payload.question,
        freshness=payload.freshness,
        max_results=payload.max_results,
        fetch_top_pages=payload.fetch_top_pages,
    )


@router.get("/history")
def list_web_history(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    service: WebIntelligenceService = Depends(get_web_service),
) -> dict:
    return {"history": service.list_history(db, limit=limit)}
