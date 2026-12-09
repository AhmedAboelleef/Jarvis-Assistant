"""Memory API endpoints: CRUD, search, context retrieval, and settings."""

from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.db.session import get_db
from app.memory.service import MemoryService

router = APIRouter(prefix="/memory", tags=["Memory"])


def get_memory_service(request: Request) -> MemoryService:
    """Retrieve shared MemoryService instance from FastAPI app state."""
    return request.app.state.memory_service


class CreateMemoryRequest(BaseModel):
    category: str = Field(..., min_length=1, max_length=32)
    content: str = Field(..., min_length=1, max_length=8000)
    memory_key: Optional[str] = Field(default=None, max_length=128)
    tags: Optional[list[str]] = None
    source: str = Field(default="user", min_length=1, max_length=32)
    approved: bool = True
    importance: int = Field(default=5, ge=1, le=10)


class UpdateMemoryRequest(BaseModel):
    category: Optional[str] = Field(default=None, min_length=1, max_length=32)
    memory_key: Optional[str] = Field(default=None, max_length=128)
    content: Optional[str] = Field(default=None, min_length=1, max_length=8000)
    tags: Optional[list[str]] = None
    approved: Optional[bool] = None
    importance: Optional[int] = Field(default=None, ge=1, le=10)


class UpdateMemorySettingsRequest(BaseModel):
    memory_enabled: Optional[bool] = None
    semantic_search_enabled: Optional[bool] = None
    max_context_items: Optional[int] = Field(default=None, ge=1, le=20)


@router.get("/settings", summary="Get long-term memory enable/disable and semantic search settings")
def get_memory_settings(
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    cfg = memory_service.get_or_init_settings(db)
    return memory_service.serialize_settings(cfg)


@router.put("/settings", summary="Update long-term memory settings")
def update_memory_settings(
    payload: UpdateMemorySettingsRequest,
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    cfg = memory_service.update_settings(
        db,
        memory_enabled=payload.memory_enabled,
        semantic_search_enabled=payload.semantic_search_enabled,
        max_context_items=payload.max_context_items,
    )
    return memory_service.serialize_settings(cfg)


@router.get("", summary="List persisted memories")
def list_memories(
    category: Optional[str] = Query(default=None),
    approved_only: bool = Query(default=False),
    limit: int = Query(default=100, ge=1, le=200),
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> list[dict[str, Any]]:
    return memory_service.list_memories(
        db,
        category=category,
        approved_only=approved_only,
        limit=limit,
    )


@router.post("", status_code=201, summary="Create or deduplicate a long-term memory")
def create_memory(
    payload: CreateMemoryRequest,
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    return memory_service.save_memory(
        db,
        category=payload.category,
        content=payload.content,
        memory_key=payload.memory_key,
        tags=payload.tags,
        source=payload.source,
        approved=payload.approved,
        importance=payload.importance,
    )


@router.get("/search", summary="Search memories using lexical + optional local vector similarity")
def search_memories(
    q: str = Query(default=""),
    category: Optional[str] = Query(default=None),
    approved_only: bool = Query(default=False),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> list[dict[str, Any]]:
    return memory_service.search_memories(
        db,
        query=q,
        category=category,
        approved_only=approved_only,
        limit=limit,
    )


@router.get("/history", summary="Search persisted conversation history")
def search_conversation_history(
    q: str = Query(default=""),
    limit: int = Query(default=15, ge=1, le=50),
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> list[dict[str, Any]]:
    return memory_service.search_conversation_history(db, query=q, limit=limit)


@router.put("/{memory_id}", summary="Update an existing memory")
def update_memory(
    memory_id: int,
    payload: UpdateMemoryRequest,
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> dict[str, Any]:
    return memory_service.update_memory(
        db,
        memory_id,
        category=payload.category,
        memory_key=payload.memory_key,
        content=payload.content,
        tags=payload.tags,
        approved=payload.approved,
        importance=payload.importance,
    )


@router.delete("/{memory_id}", status_code=204, summary="Delete a memory")
def delete_memory(
    memory_id: int,
    db: Session = Depends(get_db),
    memory_service: MemoryService = Depends(get_memory_service),
) -> None:
    memory_service.delete_memory(db, memory_id)
