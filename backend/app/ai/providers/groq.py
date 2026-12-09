"""Groq API provider adapter."""

from app.ai.providers.openai_compat import OpenAICompatProvider
from app.core.config import Settings


class GroqProvider(OpenAICompatProvider):
    """Fast inference via Groq's OpenAI-compatible API."""

    def __init__(self, settings: Settings) -> None:
        super().__init__(
            provider_id="groq",
            display_name="Groq",
            api_key=settings.groq_api_key,
            base_url=settings.groq_base_url,
            default_model_id=settings.groq_default_model,
            env_var_name="GROQ_API_KEY",
            suggested_models=[
                settings.groq_default_model,
                "llama-3.1-8b-instant",
                "mixtral-8x7b-32768",
            ],
        )
