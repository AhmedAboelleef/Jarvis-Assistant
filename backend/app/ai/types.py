"""Provider-independent AI data structures and error types."""

from dataclasses import dataclass, field
from typing import Any, Literal, Optional

ProviderId = Literal["gemini", "groq", "openrouter", "ollama"]
SUPPORTED_PROVIDERS: tuple[ProviderId, ...] = ("gemini", "groq", "openrouter", "ollama")


@dataclass
class ToolCall:
    """Normalized tool/function invocation requested by a model."""

    id: str
    name: str
    arguments: dict[str, Any] = field(default_factory=dict)


@dataclass
class AIMessage:
    """Provider-independent chat message."""

    role: Literal["system", "user", "assistant", "tool"]
    content: str
    tool_calls: list[ToolCall] = field(default_factory=list)
    tool_call_id: Optional[str] = None
    name: Optional[str] = None


@dataclass
class TokenUsage:
    """Normalized token usage metrics returned by providers when available."""

    prompt_tokens: Optional[int] = None
    completion_tokens: Optional[int] = None
    total_tokens: Optional[int] = None


@dataclass
class AIResponse:
    """Completed non-streaming or finalized streaming AI response."""

    content: str
    provider: ProviderId
    model: str
    usage: TokenUsage = field(default_factory=TokenUsage)
    tool_calls: list[ToolCall] = field(default_factory=list)
    finish_reason: Optional[str] = None


@dataclass
class AIStreamChunk:
    """Incremental chunk emitted during provider streaming."""

    delta: str = ""
    tool_calls: list[ToolCall] = field(default_factory=list)
    usage: Optional[TokenUsage] = None
    done: bool = False
    finish_reason: Optional[str] = None


@dataclass
class ProviderValidationResult:
    """Result of checking or validating a provider's credentials/connectivity."""

    provider: ProviderId
    configured: bool
    valid: bool
    status: Literal["ready", "missing_credentials", "invalid_credentials", "unreachable", "error"]
    message: str
    required_env_vars: list[str]
    models: list[str] = field(default_factory=list)
    default_model: str = ""


class AIProviderError(Exception):
    """Structured error raised by AI providers for retry and fallback orchestration."""

    def __init__(
        self,
        message: str,
        provider: ProviderId,
        error_code: str = "PROVIDER_ERROR",
        status_code: Optional[int] = None,
        retryable: bool = False,
        missing_credentials: bool = False,
    ) -> None:
        super().__init__(message)
        self.message = message
        self.provider = provider
        self.error_code = error_code
        self.status_code = status_code
        self.retryable = retryable
        self.missing_credentials = missing_credentials
