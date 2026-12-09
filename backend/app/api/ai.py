"""AI Brain API endpoints: configuration, provider validation, chat, SSE streaming, and usage."""

from dataclasses import asdict
import json
from typing import Any, Optional

from fastapi import APIRouter, Depends, Query, Request
from fastapi.responses import StreamingResponse
from pydantic import BaseModel, Field
from sqlalchemy.orm import Session

from app.ai.service import AIService
from app.db.session import get_db

router = APIRouter(prefix="/ai", tags=["AI Brain"])


def get_ai_service(request: Request) -> AIService:
    """Retrieve shared AIService instance from FastAPI app state."""
    return request.app.state.ai_service


class UpdateAIConfigRequest(BaseModel):
    active_provider: Optional[str] = None
    active_model: Optional[str] = None
    fallback_enabled: Optional[bool] = None
    fallback_providers: Optional[list[str]] = None
    temperature: Optional[float] = Field(default=None, ge=0.0, le=2.0)
    max_tokens: Optional[int] = Field(default=None, ge=64, le=32768)
    timeout_seconds: Optional[float] = Field(default=None, ge=3.0, le=180.0)
    max_retries: Optional[int] = Field(default=None, ge=0, le=5)


class CreateConversationRequest(BaseModel):
    title: str = Field(default="New Session", min_length=1, max_length=200)


class ChatRequest(BaseModel):
    message: str = Field(..., min_length=1, max_length=16000)
    conversation_id: Optional[str] = None
    provider: Optional[str] = None
    model: Optional[str] = None


def _serialize_config(config, ai_service: AIService) -> dict[str, Any]:
    return {
        "active_provider": config.active_provider,
        "active_model": config.active_model,
        "fallback_enabled": config.fallback_enabled,
        "fallback_providers": [
            item.strip() for item in config.fallback_providers.split(",") if item.strip()
        ],
        "temperature": config.temperature,
        "max_tokens": config.max_tokens,
        "timeout_seconds": config.timeout_seconds,
        "max_retries": config.max_retries,
        "updated_at": config.updated_at.isoformat(),
        "providers": ai_service.list_provider_statuses(),
    }


@router.get("/config", summary="Get active AI configuration and provider status")
def get_ai_config(
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    config = ai_service.get_or_init_config(db)
    return _serialize_config(config, ai_service)


@router.put("/config", summary="Update active AI configuration")
def update_ai_config(
    payload: UpdateAIConfigRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    config = ai_service.update_config(
        db,
        active_provider=payload.active_provider,
        active_model=payload.active_model,
        fallback_enabled=payload.fallback_enabled,
        fallback_providers=payload.fallback_providers,
        temperature=payload.temperature,
        max_tokens=payload.max_tokens,
        timeout_seconds=payload.timeout_seconds,
        max_retries=payload.max_retries,
    )
    return _serialize_config(config, ai_service)


@router.get("/providers", summary="List supported AI providers and optional live validation")
async def list_providers(
    validate: bool = Query(default=False),
    ai_service: AIService = Depends(get_ai_service),
) -> list[dict[str, Any]]:
    if validate:
        results = await ai_service.validate_all_providers()
        return [asdict(res) for res in results]
    return ai_service.list_provider_statuses()


@router.post("/providers/{provider_id}/validate", summary="Validate API credentials and discover models")
async def validate_provider(
    provider_id: str,
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    result = await ai_service.validate_provider(provider_id)
    return asdict(result)


@router.get("/conversations", summary="List persisted conversations")
def list_conversations(
    limit: int = Query(default=30, ge=1, le=100),
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> list[dict[str, Any]]:
    conversations = ai_service.list_conversations(db, limit=limit)
    return [
        {
            "id": conv.id,
            "title": conv.title,
            "message_count": len(conv.messages),
            "created_at": conv.created_at.isoformat(),
            "updated_at": conv.updated_at.isoformat(),
        }
        for conv in conversations
    ]


@router.post("/conversations", status_code=201, summary="Create a new conversation")
def create_conversation(
    payload: CreateConversationRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    conv = ai_service.create_conversation(db, title=payload.title)
    return {
        "id": conv.id,
        "title": conv.title,
        "message_count": 0,
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
    }


@router.get("/conversations/{conversation_id}", summary="Get conversation with message history")
def get_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    conv = ai_service.get_conversation(db, conversation_id)
    return {
        "id": conv.id,
        "title": conv.title,
        "created_at": conv.created_at.isoformat(),
        "updated_at": conv.updated_at.isoformat(),
        "messages": [
            {
                "id": m.id,
                "role": m.role,
                "content": m.content,
                "provider": m.provider,
                "model": m.model,
                "tool_events": json.loads(m.tool_events_json) if m.tool_events_json else [],
                "usage": {
                    "prompt_tokens": m.prompt_tokens,
                    "completion_tokens": m.completion_tokens,
                    "total_tokens": m.total_tokens,
                },
                "created_at": m.created_at.isoformat(),
            }
            for m in conv.messages
        ],
    }


@router.delete("/conversations/{conversation_id}", status_code=204, summary="Delete a conversation")
def delete_conversation(
    conversation_id: str,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> None:
    ai_service.delete_conversation(db, conversation_id)


@router.post("/chat", summary="Send a chat turn and receive full response")
async def chat_completion(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    return await ai_service.chat(
        db,
        message=payload.message,
        conversation_id=payload.conversation_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )


@router.post("/chat/stream", summary="Send a chat turn and stream SSE events")
async def chat_stream(
    payload: ChatRequest,
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> StreamingResponse:
    event_stream = ai_service.stream_chat_events(
        db,
        message=payload.message,
        conversation_id=payload.conversation_id,
        provider_override=payload.provider,
        model_override=payload.model,
    )
    return StreamingResponse(
        event_stream,
        media_type="text/event-stream",
        headers={
            "Cache-Control": "no-cache",
            "Connection": "keep-alive",
            "X-Accel-Buffering": "no",
        },
    )


@router.get("/usage", summary="Get token and latency usage metrics")
def get_ai_usage(
    limit: int = Query(default=20, ge=1, le=100),
    db: Session = Depends(get_db),
    ai_service: AIService = Depends(get_ai_service),
) -> dict[str, Any]:
    return ai_service.get_usage_summary(db, limit=limit)
