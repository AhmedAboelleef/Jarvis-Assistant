"""OpenRouter API provider adapter."""

from app.ai.providers.openai_compat import OpenAICompatProvider
from app.core.config import Settings


class OpenRouterProvider(OpenAICompatProvider):
    """Multi-model routing via OpenRouter's OpenAI-compatible API."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(
            provider_id="openrouter",
            display_name="OpenRouter",
            api_key=settings.openrouter_api_key,
            base_url=settings.openrouter_base_url,
            default_model_id=settings.openrouter_default_model,
            env_var_name="OPENROUTER_API_KEY",
            extra_headers={
                "HTTP-Referer": "http://127.0.0.1:5173",
                "X-Title": settings.app_name,
            },
            suggested_models=[
                settings.openrouter_default_model,
                "openai/gpt-4o-mini",
                "anthropic/claude-3.5-sonnet",
                "google/gemini-2.5-flash",
            ],
        )
