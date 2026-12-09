"""Abstract base interface for all JARVIS AI providers."""

from abc import ABC, abstractmethod
from collections.abc import AsyncIterator
from typing import Optional

from app.ai.tools import ToolDefinition
from app.ai.types import (
    AIMessage,
    AIResponse,
    AIStreamChunk,
    ProviderId,
    ProviderValidationResult,
)


class BaseAIProvider(ABC):
    """Contract implemented by every AI provider backend."""

    provider_id: ProviderId
    display_name: str
    requires_api_key: bool = True

    @abstractmethod
    def is_configured(self) -> bool:
        """Return True if local configuration/credentials exist to attempt a call."""

    @abstractmethod
    def default_model(self) -> str:
        """Return the provider's configured default model ID."""

    @abstractmethod
    def required_env_vars(self) -> list[str]:
        """Return environment variable names required to configure this provider."""

    @abstractmethod
    async def validate(self, timeout_seconds: float = 10.0) -> ProviderValidationResult:
        """Actively verify credentials/connectivity and discover available models."""

    @abstractmethod
    async def chat(
        self,
        messages: list[AIMessage],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        tools: Optional[list[ToolDefinition]] = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> AIResponse:
        """Execute a non-streaming chat completion request."""

    @abstractmethod
    def stream_chat(
        self,
        messages: list[AIMessage],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        tools: Optional[list[ToolDefinition]] = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> AsyncIterator[AIStreamChunk]:
        """Stream incremental response deltas and optional tool calls/usage."""
