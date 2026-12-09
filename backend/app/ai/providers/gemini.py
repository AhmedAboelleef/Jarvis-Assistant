"""Google Gemini API provider adapter."""

from collections.abc import AsyncIterator
import json
from typing import Any, Optional

import httpx

from app.ai.base import BaseAIProvider
from app.ai.http_utils import classify_http_error, execute_with_retry
from app.ai.tools import ToolDefinition
from app.ai.types import (
    AIMessage,
    AIProviderError,
    AIResponse,
    AIStreamChunk,
    ProviderId,
    ProviderValidationResult,
    TokenUsage,
    ToolCall,
)


def _extract_gemini_usage(payload: dict[str, Any]) -> TokenUsage:
    meta = payload.get("usageMetadata")
    if not isinstance(meta, dict):
        return TokenUsage()
    return TokenUsage(
        prompt_tokens=meta.get("promptTokenCount"),
        completion_tokens=meta.get("candidatesTokenCount"),
        total_tokens=meta.get("totalTokenCount"),
    )


def _serialize_gemini_payload(
    messages: list[AIMessage],
    temperature: float,
    max_tokens: int,
    tools: Optional[list[ToolDefinition]],
) -> dict[str, Any]:
    system_parts: list[dict[str, str]] = []
    contents: list[dict[str, Any]] = []

    for msg in messages:
        if msg.role == "system":
            if msg.content:
                system_parts.append({"text": msg.content})
            continue

        if msg.role == "tool":
            try:
                parsed_resp = json.loads(msg.content)
            except json.JSONDecodeError:
                parsed_resp = {"output": msg.content}
            contents.append(
                {
                    "role": "user",
                    "parts": [
                        {
                            "functionResponse": {
                                "name": msg.name or "tool",
                                "response": {"result": parsed_resp},
                            }
                        }
                    ],
                }
            )
            continue

        role = "model" if msg.role == "assistant" else "user"
        parts: list[dict[str, Any]] = []
        if msg.content:
            parts.append({"text": msg.content})
        if msg.role == "assistant" and msg.tool_calls:
            for tc in msg.tool_calls:
                parts.append(
                    {
                        "functionCall": {
                            "name": tc.name,
                            "args": tc.arguments,
                        }
                    }
                )
        if parts:
            contents.append({"role": role, "parts": parts})

    body: dict[str, Any] = {
        "contents": contents,
        "generationConfig": {
            "temperature": temperature,
            "maxOutputTokens": max_tokens,
        },
    }
    if system_parts:
        body["systemInstruction"] = {"parts": system_parts}
    if tools:
        body["tools"] = [{"functionDeclarations": [t.to_gemini_declaration() for t in tools]}]
    return body


def _parse_gemini_parts(payload: dict[str, Any]) -> tuple[str, list[ToolCall], Optional[str]]:
    candidates = payload.get("candidates") or []
    if not candidates:
        return "", [], None
    candidate = candidates[0]
    finish_reason = candidate.get("finishReason")
    parts = (candidate.get("content") or {}).get("parts") or []

    texts: list[str] = []
    tool_calls: list[ToolCall] = []
    for idx, part in enumerate(parts):
        if not isinstance(part, dict):
            continue
        if isinstance(part.get("text"), str):
            texts.append(part["text"])
        if isinstance(part.get("functionCall"), dict):
            fc = part["functionCall"]
            tool_calls.append(
                ToolCall(
                    id=f"gemini_call_{idx}_{fc.get('name', 'tool')}",
                    name=str(fc.get("name", "")),
                    arguments=fc.get("args") if isinstance(fc.get("args"), dict) else {},
                )
            )
    return "".join(texts), tool_calls, finish_reason


class GeminiProvider(BaseAIProvider):
    """Google Gemini REST + SSE streaming adapter."""

    provider_id: ProviderId = "gemini"
    display_name = "Google Gemini"
    requires_api_key = True

    def __init__(self, settings) -> None:
        self._api_key = settings.gemini_api_key.strip()
        self._base_url = settings.gemini_base_url.rstrip("/")
        self._default_model = settings.gemini_default_model.strip()
        self._suggested_models = [
            self._default_model,
            "gemini-2.5-pro",
            "gemini-2.0-flash",
        ]

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def default_model(self) -> str:
        return self._default_model

    def required_env_vars(self) -> list[str]:
        return ["GEMINI_API_KEY"]

    def _headers(self) -> dict[str, str]:
        return {
            "Content-Type": "application/json",
            "x-goog-api-key": self._api_key,
        }

    def _ensure_configured(self) -> None:
        if not self.is_configured():
            raise AIProviderError(
                message="Google Gemini API key is not configured. Set GEMINI_API_KEY in your .env file.",
                provider=self.provider_id,
                error_code="MISSING_CREDENTIALS",
                retryable=False,
                missing_credentials=True,
            )

    async def validate(self, timeout_seconds: float = 10.0) -> ProviderValidationResult:
        if not self.is_configured():
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=False,
                valid=False,
                status="missing_credentials",
                message="Set GEMINI_API_KEY in .env to enable Google Gemini.",
                required_env_vars=self.required_env_vars(),
                models=self._suggested_models,
                default_model=self._default_model,
            )

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.get(
                    f"{self._base_url}/models",
                    headers={"x-goog-api-key": self._api_key},
                )

            if response.status_code in (400, 401, 403):
                return ProviderValidationResult(
                    provider=self.provider_id,
                    configured=True,
                    valid=False,
                    status="invalid_credentials",
                    message=f"Google Gemini rejected the configured API key (HTTP {response.status_code}).",
                    required_env_vars=self.required_env_vars(),
                    models=self._suggested_models,
                    default_model=self._default_model,
                )

            if response.status_code >= 400:
                return ProviderValidationResult(
                    provider=self.provider_id,
                    configured=True,
                    valid=False,
                    status="error",
                    message=f"Gemini validation returned HTTP {response.status_code}.",
                    required_env_vars=self.required_env_vars(),
                    models=self._suggested_models,
                    default_model=self._default_model,
                )

            payload = response.json()
            raw_models = payload.get("models", []) if isinstance(payload, dict) else []
            models = [
                str(m["name"]).replace("models/", "")
                for m in raw_models
                if isinstance(m, dict)
                and m.get("name")
                and "generateContent" in (m.get("supportedGenerationMethods") or [])
            ]
            resolved_models = models[:50] if models else self._suggested_models
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=True,
                status="ready",
                message=f"Google Gemini credentials validated ({len(resolved_models)} models available).",
                required_env_vars=self.required_env_vars(),
                models=resolved_models,
                default_model=self._default_model,
            )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=False,
                status="unreachable",
                message=f"Could not reach Google Gemini API: {exc}",
                required_env_vars=self.required_env_vars(),
                models=self._suggested_models,
                default_model=self._default_model,
            )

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
        self._ensure_configured()
        body = _serialize_gemini_payload(messages, temperature, max_tokens, tools)
        url = f"{self._base_url}/models/{model}:generateContent"

        async def _call() -> AIResponse:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(url, headers=self._headers(), json=body)
            if response.status_code >= 400:
                raise classify_http_error(self.provider_id, response.status_code, response.text[:400])

            data = response.json()
            text, tool_calls, finish_reason = _parse_gemini_parts(data)
            return AIResponse(
                content=text,
                provider=self.provider_id,
                model=model,
                usage=_extract_gemini_usage(data),
                tool_calls=tool_calls,
                finish_reason=finish_reason,
            )

        return await execute_with_retry(self.provider_id, max_retries, _call)

    async def stream_chat(
        self,
        messages: list[AIMessage],
        model: str,
        temperature: float = 0.7,
        max_tokens: int = 2048,
        tools: Optional[list[ToolDefinition]] = None,
        timeout_seconds: float = 30.0,
        max_retries: int = 2,
    ) -> AsyncIterator[AIStreamChunk]:
        self._ensure_configured()
        body = _serialize_gemini_payload(messages, temperature, max_tokens, tools)
        url = f"{self._base_url}/models/{model}:streamGenerateContent?alt=sse"

        client = httpx.AsyncClient(timeout=timeout_seconds)
        try:
            async def _open_stream() -> httpx.Response:
                req = client.build_request("POST", url, headers=self._headers(), json=body)
                resp = await client.send(req, stream=True)
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", errors="replace")
                    await resp.aclose()
                    raise classify_http_error(self.provider_id, resp.status_code, raw[:400])
                return resp

            response = await execute_with_retry(self.provider_id, max_retries, _open_stream)
            collected_tools: list[ToolCall] = []
            last_usage: Optional[TokenUsage] = None
            last_reason: Optional[str] = None

            try:
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[len("data:") :].strip()
                    if not data_str or data_str == "[DONE]":
                        continue
                    try:
                        chunk_data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if isinstance(chunk_data.get("usageMetadata"), dict):
                        last_usage = _extract_gemini_usage(chunk_data)

                    text, tool_calls, finish_reason = _parse_gemini_parts(chunk_data)
                    if finish_reason:
                        last_reason = finish_reason
                    if tool_calls:
                        collected_tools.extend(tool_calls)
                    if text:
                        yield AIStreamChunk(delta=text)

                yield AIStreamChunk(
                    tool_calls=collected_tools,
                    usage=last_usage,
                    done=True,
                    finish_reason=last_reason,
                )
            finally:
                await response.aclose()
        finally:
            await client.aclose()
