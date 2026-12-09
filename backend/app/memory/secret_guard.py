"""Security guard ensuring API keys, passwords, and secrets are never persisted in memory."""

import re
from typing import Optional

from app.core.exceptions import JarvisError

SENSITIVE_KEY_NAMES = {
    "api_key",
    "apikey",
    "secret",
    "secret_key",
    "password",
    "passwd",
    "passphrase",
    "token",
    "access_token",
    "refresh_token",
    "auth_token",
    "bearer_token",
    "private_key",
    "client_secret",
    "credential",
    "credentials",
    "jwt",
    "session_secret",
    "gemini_api_key",
    "groq_api_key",
    "openrouter_api_key",
    "openai_api_key",
    "anthropic_api_key",
    "whatsapp_access_token",
}

SECRET_VALUE_PATTERNS: list[tuple[str, re.Pattern[str]]] = [
    ("OpenAI/OpenRouter-style key", re.compile(r"\bsk-(?:or-v1-)?[A-Za-z0-9_-]{16,}\b")),
    ("Groq API key", re.compile(r"\bgsk_[A-Za-z0-9]{16,}\b")),
    ("Google API key", re.compile(r"\bAIza[0-9A-Za-z_-]{20,}\b")),
    ("GitHub token", re.compile(r"\b(?:ghp|gho|ghu|ghs|github_pat)_[A-Za-z0-9_]{16,}\b")),
    ("Slack token", re.compile(r"\bxox[baprs]-[A-Za-z0-9-]{10,}\b")),
    ("AWS access key", re.compile(r"\bAKIA[0-9A-Z]{16}\b")),
    ("JWT token", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}\b")),
    ("Bearer token", re.compile(r"\bBearer\s+[A-Za-z0-9._-]{16,}\b", re.IGNORECASE)),
    ("Private key block", re.compile(r"-----BEGIN [A-Z0-9 ]*PRIVATE KEY-----")),
    (
        "Credential assignment",
        re.compile(
            r"\b(?:api[_-]?key|secret[_-]?key|password|passwd|passphrase|access[_-]?token|refresh[_-]?token|auth[_-]?token|private[_-]?key)\b\s*(?:[:=]|is)\s*['\"]?[^\s'\"]{4,}",
            re.IGNORECASE,
        ),
    ),
    (
        "Arabic credential assignment",
        re.compile(r"(?:كلمة\s*السر|كلمة\s*المرور|الباسورد)\s*(?:[:=]|هي|هو)\s*\S{4,}"),
    ),
]


class SecretRejectedError(JarvisError):
    """Raised when a memory entry appears to contain credentials or secrets."""

    def __init__(self, reason: str) -> None:
        super().__init__(
            message=f"Memory rejected for security: {reason}. API keys, passwords, and secrets must never be stored in memory.",
            status_code=400,
            error_code="SECRET_NOT_ALLOWED",
        )


def assert_no_secrets(
    content: str,
    memory_key: Optional[str] = None,
    tags: Optional[list[str]] = None,
) -> None:
    """Validate that memory key, tags, and content do not contain credentials or secrets."""
    if memory_key:
        norm_key = memory_key.strip().lower().replace("-", "_").replace(" ", "_")
        if norm_key in SENSITIVE_KEY_NAMES or any(
            token in norm_key for token in ("password", "secret", "api_key", "apikey", "private_key", "access_token")
        ):
            raise SecretRejectedError(f"sensitive key name '{memory_key}' is not permitted")

    if tags:
        for tag in tags:
            norm_tag = tag.strip().lower().replace("-", "_")
            if norm_tag in SENSITIVE_KEY_NAMES:
                raise SecretRejectedError(f"sensitive tag '{tag}' is not permitted")

    for label, pattern in SECRET_VALUE_PATTERNS:
        if pattern.search(content):
            raise SecretRejectedError(f"detected potential {label}")
