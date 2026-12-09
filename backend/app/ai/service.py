"""AIService orchestrator: configuration, provider fallback, tool execution, streaming, and usage tracking."""

from collections.abc import AsyncIterator
from datetime import datetime, timezone
import json
import logging
import time
from typing import TYPE_CHECKING, Any, Optional

from sqlalchemy import desc, func, select
from sqlalchemy.orm import Session

from app.ai.base import BaseAIProvider
from app.ai.personality import build_jarvis_system_prompt
from app.ai.providers import (
    GeminiProvider,
    GroqProvider,
    OllamaProvider,
    OpenRouterProvider,
)
from app.ai.tools import ToolRegistry
from app.ai.types import (
    AIMessage,
    AIProviderError,
    AIResponse,
    ProviderId,
    ProviderValidationResult,
    SUPPORTED_PROVIDERS,
    TokenUsage,
    ToolCall,
)
from app.core.config import Settings
from app.core.exceptions import JarvisError, NotFoundError
from app.db.models import AIConfig, AIUsageRecord, ChatMessage, Conversation

if TYPE_CHECKING:
    from app.automation.service import AutomationEngineService
    from app.memory.service import MemoryService
    from app.pc_agent.service import PCAgentService
    from app.web_intelligence.service import WebIntelligenceService
    from app.whatsapp.service import WhatsAppService

logger = logging.getLogger("jarvis.ai.service")
MAX_TOOL_ROUNDS = 3
MAX_CONTEXT_MESSAGES = 30


class AIUnavailableError(JarvisError):
    """Raised when no configured AI provider succeeded for the request."""

    def __init__(self, message: str, details: Optional[dict[str, Any]] = None) -> None:
        super().__init__(
            message=message,
            status_code=503,
            error_code="AI_PROVIDER_UNAVAILABLE",
            details=details,
        )


class AIService:
    """Coordinates provider selection, fallback, tool use, streaming, and SQLite persistence."""

    def __init__(
        self,
        settings: Settings,
        memory_service: Optional["MemoryService"] = None,
        pc_agent_service: Optional["PCAgentService"] = None,
        whatsapp_service: Optional["WhatsAppService"] = None,
        automation_service: Optional["AutomationEngineService"] = None,
        web_service: Optional["WebIntelligenceService"] = None,
    ) -> None:
        self._settings = settings
        self._memory_service = memory_service
        self._pc_agent_service = pc_agent_service
        self._whatsapp_service = whatsapp_service
        self._automation_service = automation_service
        self._web_service = web_service
        self._providers: dict[ProviderId, BaseAIProvider] = {
            "gemini": GeminiProvider(settings),
            "groq": GroqProvider(settings),
            "openrouter": OpenRouterProvider(settings),
            "ollama": OllamaProvider(settings),
        }
        self._tools = ToolRegistry(
            memory_service=memory_service,
            pc_agent_service=pc_agent_service,
            whatsapp_service=whatsapp_service,
            automation_service=automation_service,
            web_service=web_service,
        )

    @property
    def providers(self) -> dict[ProviderId, BaseAIProvider]:
        return self._providers

    def get_provider(self, provider_id: str) -> BaseAIProvider:
        normalized = provider_id.strip().lower()
        if normalized not in self._providers:
            raise JarvisError(
                message=f"Unsupported AI provider '{provider_id}'. Supported: {', '.join(SUPPORTED_PROVIDERS)}",
                status_code=400,
                error_code="INVALID_AI_PROVIDER",
            )
        return self._providers[normalized]  # type: ignore[index]

    def get_or_init_config(self, db: Session) -> AIConfig:
        """Fetch persisted AI configuration, seeding from .env defaults if absent."""
        config = db.get(AIConfig, 1)
        if config is None:
            default_provider = self._settings.ai_default_provider.strip().lower()
            if default_provider not in self._providers:
                default_provider = "gemini"
            provider = self._providers[default_provider]  # type: ignore[index]
            default_model = self._settings.ai_default_model.strip() or provider.default_model()

            config = AIConfig(
                id=1,
                active_provider=default_provider,
                active_model=default_model,
                fallback_enabled=True,
                fallback_providers=",".join(self._settings.ai_fallback_list),
                temperature=0.7,
                max_tokens=2048,
                timeout_seconds=self._settings.ai_timeout_seconds,
                max_retries=self._settings.ai_max_retries,
            )
            db.add(config)
            db.commit()
            db.refresh(config)
        return config

    def update_config(
        self,
        db: Session,
        *,
        active_provider: Optional[str] = None,
        active_model: Optional[str] = None,
        fallback_enabled: Optional[bool] = None,
        fallback_providers: Optional[list[str]] = None,
        temperature: Optional[float] = None,
        max_tokens: Optional[int] = None,
        timeout_seconds: Optional[float] = None,
        max_retries: Optional[int] = None,
    ) -> AIConfig:
        """Update and persist AI configuration settings."""
        config = self.get_or_init_config(db)

        if active_provider is not None:
            provider = self.get_provider(active_provider)
            if provider.provider_id != config.active_provider and active_model is None:
                config.active_model = provider.default_model()
            config.active_provider = provider.provider_id

        if active_model is not None:
            cleaned = active_model.strip()
            current_provider = self.get_provider(config.active_provider)
            config.active_model = cleaned or current_provider.default_model()

        if fallback_enabled is not None:
            config.fallback_enabled = fallback_enabled

        if fallback_providers is not None:
            valid_fallbacks = []
            for item in fallback_providers:
                pid = self.get_provider(item).provider_id
                if pid not in valid_fallbacks:
                    valid_fallbacks.append(pid)
            config.fallback_providers = ",".join(valid_fallbacks)

        if temperature is not None:
            config.temperature = max(0.0, min(2.0, float(temperature)))

        if max_tokens is not None:
            config.max_tokens = max(64, min(32768, int(max_tokens)))

        if timeout_seconds is not None:
            config.timeout_seconds = max(3.0, min(180.0, float(timeout_seconds)))

        if max_retries is not None:
            config.max_retries = max(0, min(5, int(max_retries)))

        config.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(config)
        return config

    def list_provider_statuses(self) -> list[dict[str, Any]]:
        """Return immediate non-secret configuration status for all 4 providers."""
        statuses: list[dict[str, Any]] = []
        for pid in SUPPORTED_PROVIDERS:
            provider = self._providers[pid]
            configured = provider.is_configured()
            statuses.append(
                {
                    "provider": pid,
                    "display_name": provider.display_name,
                    "requires_api_key": provider.requires_api_key,
                    "configured": configured,
                    "default_model": provider.default_model(),
                    "required_env_vars": provider.required_env_vars(),
                    "status": "configured" if configured else "missing_credentials",
                    "message": (
                        f"{provider.display_name} credentials/URL configured."
                        if configured
                        else f"Set {', '.join(provider.required_env_vars())} in .env to enable {provider.display_name}."
                    ),
                }
            )
        return statuses

    async def validate_provider(
        self,
        provider_id: str,
        timeout_seconds: float = 10.0,
    ) -> ProviderValidationResult:
        """Actively probe a provider's credentials or local daemon and list models."""
        provider = self.get_provider(provider_id)
        return await provider.validate(timeout_seconds=timeout_seconds)

    async def validate_all_providers(self, timeout_seconds: float = 8.0) -> list[ProviderValidationResult]:
        """Probe all supported providers and return their live statuses."""
        results: list[ProviderValidationResult] = []
        for pid in SUPPORTED_PROVIDERS:
            results.append(await self._providers[pid].validate(timeout_seconds=timeout_seconds))
        return results

    def _resolve_provider_chain(
        self,
        config: AIConfig,
        override_provider: Optional[str] = None,
        override_model: Optional[str] = None,
    ) -> list[tuple[BaseAIProvider, str]]:
        primary_id = override_provider or config.active_provider
        primary_provider = self.get_provider(primary_id)
        primary_model = (
            (override_model or "").strip()
            or (config.active_model.strip() if primary_provider.provider_id == config.active_provider else "")
            or primary_provider.default_model()
        )

        chain: list[tuple[BaseAIProvider, str]] = [(primary_provider, primary_model)]

        if config.fallback_enabled:
            for item in config.fallback_providers.split(","):
                item_clean = item.strip().lower()
                if not item_clean or item_clean not in self._providers:
                    continue
                fb_provider = self._providers[item_clean]  # type: ignore[index]
                if fb_provider.provider_id == primary_provider.provider_id:
                    continue
                chain.append((fb_provider, fb_provider.default_model()))

        return chain

    # ------------------------------------------------------------------
    # Conversation persistence helpers
    # ------------------------------------------------------------------
    def list_conversations(self, db: Session, limit: int = 30) -> list[Conversation]:
        stmt = select(Conversation).order_by(desc(Conversation.updated_at)).limit(limit)
        return list(db.scalars(stmt).all())

    def create_conversation(self, db: Session, title: str = "New Session") -> Conversation:
        conv = Conversation(title=title.strip()[:200] or "New Session")
        db.add(conv)
        db.commit()
        db.refresh(conv)
        return conv

    def get_conversation(self, db: Session, conversation_id: str) -> Conversation:
        conv = db.get(Conversation, conversation_id)
        if conv is None:
            raise NotFoundError(f"Conversation '{conversation_id}' not found")
        return conv

    def delete_conversation(self, db: Session, conversation_id: str) -> None:
        conv = self.get_conversation(db, conversation_id)
        db.delete(conv)
        db.commit()

    def _prepare_turn(
        self,
        db: Session,
        prompt: str,
        conversation_id: Optional[str],
    ) -> tuple[Conversation, list[AIMessage]]:
        clean_prompt = prompt.strip()
        if not clean_prompt:
            raise JarvisError("Message cannot be empty", status_code=422, error_code="EMPTY_PROMPT")

        if conversation_id:
            conv = self.get_conversation(db, conversation_id)
        else:
            auto_title = clean_prompt[:56] + ("..." if len(clean_prompt) > 56 else "")
            conv = self.create_conversation(db, title=auto_title)

        history_stmt = (
            select(ChatMessage)
            .where(ChatMessage.conversation_id == conv.id)
            .order_by(ChatMessage.id)
        )
        prior_rows = list(db.scalars(history_stmt).all())[-MAX_CONTEXT_MESSAGES:]

        user_row = ChatMessage(
            conversation_id=conv.id,
            role="user",
            content=clean_prompt,
        )
        db.add(user_row)
        conv.updated_at = datetime.now(timezone.utc)
        db.commit()
        db.refresh(user_row)

        retrieved_memories = (
            self._memory_service.retrieve_relevant_context(db, clean_prompt)
            if self._memory_service is not None
            else []
        )

        ai_messages: list[AIMessage] = [
            AIMessage(
                role="system",
                content=build_jarvis_system_prompt(
                    self._tools.names,
                    memories=retrieved_memories,
                ),
            )
        ]
        for row in prior_rows:
            if row.role in ("user", "assistant"):
                ai_messages.append(AIMessage(role=row.role, content=row.content))  # type: ignore[arg-type]
        ai_messages.append(AIMessage(role="user", content=clean_prompt))

        return conv, ai_messages

    def _record_usage(
        self,
        db: Session,
        *,
        conversation_id: Optional[str],
        provider: str,
        model: str,
        usage: TokenUsage,
        latency_ms: float,
        status: str,
        error_message: Optional[str] = None,
    ) -> None:
        record = AIUsageRecord(
            conversation_id=conversation_id,
            provider=provider,
            model=model,
            prompt_tokens=usage.prompt_tokens,
            completion_tokens=usage.completion_tokens,
            total_tokens=usage.total_tokens,
            latency_ms=round(latency_ms, 2),
            status=status,
            error_message=error_message,
        )
        db.add(record)
        db.commit()

    def _accumulate_usage(self, total: TokenUsage, delta: Optional[TokenUsage]) -> TokenUsage:
        if delta is None:
            return total
        p = (total.prompt_tokens or 0) + (delta.prompt_tokens or 0) if (total.prompt_tokens is not None or delta.prompt_tokens is not None) else None
        c = (total.completion_tokens or 0) + (delta.completion_tokens or 0) if (total.completion_tokens is not None or delta.completion_tokens is not None) else None
        t = (total.total_tokens or 0) + (delta.total_tokens or 0) if (total.total_tokens is not None or delta.total_tokens is not None) else None
        if t is None and (p is not None or c is not None):
            t = (p or 0) + (c or 0)
        return TokenUsage(prompt_tokens=p, completion_tokens=c, total_tokens=t)

    # ------------------------------------------------------------------
    # Non-streaming chat with tool execution & provider fallback
    # ------------------------------------------------------------------
    async def chat(
        self,
        db: Session,
        *,
        message: str,
        conversation_id: Optional[str] = None,
        provider_override: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> dict[str, Any]:
        config = self.get_or_init_config(db)
        chain = self._resolve_provider_chain(config, provider_override, model_override)
        conv, base_messages = self._prepare_turn(db, message, conversation_id)

        attempts: list[dict[str, Any]] = []

        for idx, (provider, model) in enumerate(chain):
            started = time.perf_counter()
            if not provider.is_configured():
                msg = (
                    f"{provider.display_name} is not configured. "
                    f"Set {', '.join(provider.required_env_vars())} in .env."
                )
                attempts.append({"provider": provider.provider_id, "model": model, "error": msg, "code": "MISSING_CREDENTIALS"})
                continue

            try:
                working_messages = list(base_messages)
                total_usage = TokenUsage()
                tool_events: list[dict[str, Any]] = []
                final_response: Optional[AIResponse] = None

                for _round in range(MAX_TOOL_ROUNDS + 1):
                    response = await provider.chat(
                        messages=working_messages,
                        model=model,
                        temperature=config.temperature,
                        max_tokens=config.max_tokens,
                        tools=self._tools.definitions,
                        timeout_seconds=config.timeout_seconds,
                        max_retries=config.max_retries,
                    )
                    total_usage = self._accumulate_usage(total_usage, response.usage)

                    if not response.tool_calls:
                        final_response = response
                        break

                    working_messages.append(
                        AIMessage(
                            role="assistant",
                            content=response.content,
                            tool_calls=response.tool_calls,
                        )
                    )
                    for tc in response.tool_calls:
                        tool_output = await self._tools.execute_async(tc.name, tc.arguments, db)
                        tool_events.append(
                            {"name": tc.name, "arguments": tc.arguments, "output": tool_output}
                        )
                        working_messages.append(
                            AIMessage(
                                role="tool",
                                name=tc.name,
                                tool_call_id=tc.id,
                                content=tool_output,
                            )
                        )

                if final_response is None:
                    raise AIProviderError(
                        "Exceeded maximum tool call rounds without final response",
                        provider=provider.provider_id,
                        error_code="TOOL_LOOP_EXCEEDED",
                    )

                latency_ms = (time.perf_counter() - started) * 1000
                fallback_used = idx > 0
                assistant_row = ChatMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content=final_response.content,
                    provider=provider.provider_id,
                    model=final_response.model,
                    tool_events_json=json.dumps(tool_events) if tool_events else None,
                    prompt_tokens=total_usage.prompt_tokens,
                    completion_tokens=total_usage.completion_tokens,
                    total_tokens=total_usage.total_tokens,
                )
                db.add(assistant_row)
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(assistant_row)

                self._record_usage(
                    db,
                    conversation_id=conv.id,
                    provider=provider.provider_id,
                    model=final_response.model,
                    usage=total_usage,
                    latency_ms=latency_ms,
                    status="fallback" if fallback_used else "success",
                )

                return {
                    "conversation_id": conv.id,
                    "message_id": assistant_row.id,
                    "content": final_response.content,
                    "provider": provider.provider_id,
                    "model": final_response.model,
                    "fallback_used": fallback_used,
                    "attempted_providers": [a["provider"] for a in attempts] + [provider.provider_id],
                    "tool_events": tool_events,
                    "usage": {
                        "prompt_tokens": total_usage.prompt_tokens,
                        "completion_tokens": total_usage.completion_tokens,
                        "total_tokens": total_usage.total_tokens,
                    },
                    "latency_ms": round(latency_ms, 2),
                }
            except AIProviderError as exc:
                latency_ms = (time.perf_counter() - started) * 1000
                logger.warning("AI provider %s failed: %s", provider.provider_id, exc.message)
                attempts.append(
                    {
                        "provider": provider.provider_id,
                        "model": model,
                        "error": exc.message,
                        "code": exc.error_code,
                    }
                )
                self._record_usage(
                    db,
                    conversation_id=conv.id,
                    provider=provider.provider_id,
                    model=model,
                    usage=TokenUsage(),
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )

        summary = "; ".join(f"{a['provider']}: {a['error']}" for a in attempts)
        raise AIUnavailableError(
            message=(
                "No configured AI provider was able to respond. "
                "Configure an API key (GEMINI_API_KEY, GROQ_API_KEY, OPENROUTER_API_KEY) in .env "
                "or start local Ollama."
            ),
            details={"attempts": attempts, "summary": summary},
        )

    # ------------------------------------------------------------------
    # SSE Streaming chat with tool execution & provider fallback
    # ------------------------------------------------------------------
    async def stream_chat_events(
        self,
        db: Session,
        *,
        message: str,
        conversation_id: Optional[str] = None,
        provider_override: Optional[str] = None,
        model_override: Optional[str] = None,
    ) -> AsyncIterator[str]:
        """Yield Server-Sent Events (meta, tool, delta, done, error) for real-time streaming."""
        config = self.get_or_init_config(db)
        chain = self._resolve_provider_chain(config, provider_override, model_override)
        conv, base_messages = self._prepare_turn(db, message, conversation_id)

        def _sse(event: str, data: dict[str, Any]) -> str:
            return f"event: {event}\ndata: {json.dumps(data, ensure_ascii=False)}\n\n"

        attempts: list[dict[str, Any]] = []

        for idx, (provider, model) in enumerate(chain):
            started = time.perf_counter()
            if not provider.is_configured():
                msg = (
                    f"{provider.display_name} is not configured. "
                    f"Set {', '.join(provider.required_env_vars())} in .env."
                )
                attempts.append({"provider": provider.provider_id, "model": model, "error": msg, "code": "MISSING_CREDENTIALS"})
                continue

            working_messages = list(base_messages)
            total_usage = TokenUsage()
            tool_events: list[dict[str, Any]] = []
            full_text_parts: list[str] = []
            meta_emitted = False

            try:
                for _round in range(MAX_TOOL_ROUNDS + 1):
                    round_text_parts: list[str] = []
                    round_tools: list[ToolCall] = []

                    async for chunk in provider.stream_chat(
                        messages=working_messages,
                        model=model,
                        temperature=config.temperature,
                        max_tokens=config.max_tokens,
                        tools=self._tools.definitions,
                        timeout_seconds=config.timeout_seconds,
                        max_retries=config.max_retries,
                    ):
                        if not meta_emitted:
                            meta_emitted = True
                            yield _sse(
                                "meta",
                                {
                                    "conversation_id": conv.id,
                                    "provider": provider.provider_id,
                                    "model": model,
                                    "fallback_used": idx > 0,
                                    "attempted_providers": [a["provider"] for a in attempts]
                                    + [provider.provider_id],
                                },
                            )

                        if chunk.delta:
                            round_text_parts.append(chunk.delta)
                            full_text_parts.append(chunk.delta)
                            yield _sse("delta", {"text": chunk.delta})

                        if chunk.usage is not None:
                            total_usage = self._accumulate_usage(total_usage, chunk.usage)

                        if chunk.tool_calls:
                            round_tools.extend(chunk.tool_calls)

                    if not round_tools:
                        break

                    working_messages.append(
                        AIMessage(
                            role="assistant",
                            content="".join(round_text_parts),
                            tool_calls=round_tools,
                        )
                    )
                    for tc in round_tools:
                        tool_output = await self._tools.execute_async(tc.name, tc.arguments, db)
                        tool_record = {
                            "name": tc.name,
                            "arguments": tc.arguments,
                            "output": tool_output,
                        }
                        tool_events.append(tool_record)
                        yield _sse("tool", tool_record)
                        working_messages.append(
                            AIMessage(
                                role="tool",
                                name=tc.name,
                                tool_call_id=tc.id,
                                content=tool_output,
                            )
                        )

                final_text = "".join(full_text_parts)
                latency_ms = (time.perf_counter() - started) * 1000
                fallback_used = idx > 0

                assistant_row = ChatMessage(
                    conversation_id=conv.id,
                    role="assistant",
                    content=final_text,
                    provider=provider.provider_id,
                    model=model,
                    tool_events_json=json.dumps(tool_events) if tool_events else None,
                    prompt_tokens=total_usage.prompt_tokens,
                    completion_tokens=total_usage.completion_tokens,
                    total_tokens=total_usage.total_tokens,
                )
                db.add(assistant_row)
                conv.updated_at = datetime.now(timezone.utc)
                db.commit()
                db.refresh(assistant_row)

                self._record_usage(
                    db,
                    conversation_id=conv.id,
                    provider=provider.provider_id,
                    model=model,
                    usage=total_usage,
                    latency_ms=latency_ms,
                    status="fallback" if fallback_used else "success",
                )

                yield _sse(
                    "done",
                    {
                        "conversation_id": conv.id,
                        "message_id": assistant_row.id,
                        "provider": provider.provider_id,
                        "model": model,
                        "fallback_used": fallback_used,
                        "tool_events": tool_events,
                        "usage": {
                            "prompt_tokens": total_usage.prompt_tokens,
                            "completion_tokens": total_usage.completion_tokens,
                            "total_tokens": total_usage.total_tokens,
                        },
                        "latency_ms": round(latency_ms, 2),
                    },
                )
                return
            except AIProviderError as exc:
                latency_ms = (time.perf_counter() - started) * 1000
                logger.warning("Streaming failed on %s: %s", provider.provider_id, exc.message)
                attempts.append(
                    {
                        "provider": provider.provider_id,
                        "model": model,
                        "error": exc.message,
                        "code": exc.error_code,
                    }
                )
                self._record_usage(
                    db,
                    conversation_id=conv.id,
                    provider=provider.provider_id,
                    model=model,
                    usage=TokenUsage(),
                    latency_ms=latency_ms,
                    status="error",
                    error_message=exc.message,
                )
                # If partial tokens were already emitted mid-stream, do not silently splice another provider
                if full_text_parts:
                    yield _sse(
                        "error",
                        {
                            "code": exc.error_code,
                            "message": f"Stream interrupted on {provider.provider_id}: {exc.message}",
                            "conversation_id": conv.id,
                            "attempts": attempts,
                            "configuration_required": exc.missing_credentials,
                        },
                    )
                    return

        yield _sse(
            "error",
            {
                "code": "AI_PROVIDER_UNAVAILABLE",
                "message": (
                    "No configured AI provider was able to respond. "
                    "Add an API key (GEMINI_API_KEY, GROQ_API_KEY, or OPENROUTER_API_KEY) in .env "
                    "or start local Ollama."
                ),
                "conversation_id": conv.id,
                "attempts": attempts,
                "configuration_required": True,
            },
        )

    def get_usage_summary(self, db: Session, limit: int = 20) -> dict[str, Any]:
        """Aggregate token usage, request counts, and recent AI calls from SQLite."""
        totals_row = db.execute(
            select(
                func.count(AIUsageRecord.id),
                func.coalesce(func.sum(AIUsageRecord.prompt_tokens), 0),
                func.coalesce(func.sum(AIUsageRecord.completion_tokens), 0),
                func.coalesce(func.sum(AIUsageRecord.total_tokens), 0),
            )
        ).one()

        by_provider_rows = db.execute(
            select(
                AIUsageRecord.provider,
                func.count(AIUsageRecord.id),
                func.coalesce(func.sum(AIUsageRecord.total_tokens), 0),
            ).group_by(AIUsageRecord.provider)
        ).all()

        recent_rows = list(
            db.scalars(
                select(AIUsageRecord).order_by(desc(AIUsageRecord.id)).limit(limit)
            ).all()
        )

        return {
            "total_requests": int(totals_row[0] or 0),
            "total_prompt_tokens": int(totals_row[1] or 0),
            "total_completion_tokens": int(totals_row[2] or 0),
            "total_tokens": int(totals_row[3] or 0),
            "by_provider": [
                {
                    "provider": row[0],
                    "requests": int(row[1] or 0),
                    "total_tokens": int(row[2] or 0),
                }
                for row in by_provider_rows
            ],
            "recent": [
                {
                    "id": r.id,
                    "conversation_id": r.conversation_id,
                    "provider": r.provider,
                    "model": r.model,
                    "prompt_tokens": r.prompt_tokens,
                    "completion_tokens": r.completion_tokens,
                    "total_tokens": r.total_tokens,
                    "latency_ms": r.latency_ms,
                    "status": r.status,
                    "error_message": r.error_message,
                    "created_at": r.created_at.isoformat(),
                }
                for r in recent_rows
            ],
        }
