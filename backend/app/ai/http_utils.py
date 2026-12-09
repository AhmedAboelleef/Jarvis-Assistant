"""Shared async HTTP retry, timeout, and error classification helpers for AI providers."""

import asyncio
import logging
from typing import Awaitable, Callable, TypeVar

import httpx

from app.ai.types import AIProviderError, ProviderId

logger = logging.getLogger("jarvis.ai.http")
T = TypeVar("T")

RETRYABLE_STATUS_CODES = {408, 429, 500, 502, 503, 504}


def classify_http_error(
    provider: ProviderId,
    status_code: int,
    detail: str,
) -> AIProviderError:
    """Convert an HTTP error status from an AI provider into a structured AIProviderError."""
    if status_code in (401, 403):
        return AIProviderError(
            message=f"{provider} rejected credentials (HTTP {status_code}): {detail}",
            provider=provider,
            error_code="INVALID_CREDENTIALS",
            status_code=status_code,
            retryable=False,
        )
    if status_code == 404:
        return AIProviderError(
            message=f"{provider} endpoint or model not found (HTTP 404): {detail}",
            provider=provider,
            error_code="MODEL_OR_ENDPOINT_NOT_FOUND",
            status_code=status_code,
            retryable=False,
        )
    if status_code == 429:
        return AIProviderError(
            message=f"{provider} rate limit exceeded (HTTP 429): {detail}",
            provider=provider,
            error_code="RATE_LIMITED",
            status_code=status_code,
            retryable=True,
        )
    if status_code in RETRYABLE_STATUS_CODES:
        return AIProviderError(
            message=f"{provider} temporary service error (HTTP {status_code}): {detail}",
            provider=provider,
            error_code="UPSTREAM_UNAVAILABLE",
            status_code=status_code,
            retryable=True,
        )
    return AIProviderError(
        message=f"{provider} request failed (HTTP {status_code}): {detail}",
        provider=provider,
        error_code="BAD_REQUEST",
        status_code=status_code,
        retryable=False,
    )


async def execute_with_retry(
    provider: ProviderId,
    max_retries: int,
    operation: Callable[[], Awaitable[T]],
) -> T:
    """Run an async provider operation with exponential backoff on transient errors."""
    attempts = max(0, max_retries) + 1
    last_error: AIProviderError | None = None

    for attempt in range(attempts):
        try:
            return await operation()
        except AIProviderError as exc:
            last_error = exc
            if not exc.retryable or attempt >= attempts - 1:
                raise
            delay = 0.5 * (2**attempt)
            logger.warning(
                "Retryable AI error from %s (attempt %d/%d): %s; retrying in %.1fs",
                provider,
                attempt + 1,
                attempts,
                exc.message,
                delay,
            )
            await asyncio.sleep(delay)
        except httpx.TimeoutException as exc:
            last_error = AIProviderError(
                message=f"{provider} request timed out: {exc}",
                provider=provider,
                error_code="TIMEOUT",
                retryable=True,
            )
            if attempt >= attempts - 1:
                raise last_error from exc
            delay = 0.5 * (2**attempt)
            logger.warning(
                "Timeout from %s (attempt %d/%d); retrying in %.1fs",
                provider,
                attempt + 1,
                attempts,
                delay,
            )
            await asyncio.sleep(delay)
        except httpx.RequestError as exc:
            last_error = AIProviderError(
                message=f"{provider} connection error: {exc}",
                provider=provider,
                error_code="CONNECTION_ERROR",
                retryable=True,
            )
            if attempt >= attempts - 1:
                raise last_error from exc
            delay = 0.5 * (2**attempt)
            logger.warning(
                "Connection error from %s (attempt %d/%d); retrying in %.1fs",
                provider,
                attempt + 1,
                attempts,
                delay,
            )
            await asyncio.sleep(delay)

    assert last_error is not None
    raise last_error
