"""Shared OpenAI-compatible chat, streaming SSE, tool-call, and validation engine."""

from collections.abc import AsyncIterator
import json
import logging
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

logger = logging.getLogger("jarvis.ai.openai_compat")


def _serialize_openai_messages(messages: list[AIMessage]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for msg in messages:
        if msg.role == "tool":
            serialized.append(
                {
                    "role": "tool",
                    "tool_call_id": msg.tool_call_id or "call_0",
                    "content": msg.content,
                }
            )
            continue

        entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "assistant" and msg.tool_calls:
            entry["tool_calls"] = [
                {
                    "id": tc.id,
                    "type": "function",
                    "function": {
                        "name": tc.name,
                        "arguments": json.dumps(tc.arguments),
                    },
                }
                for tc in msg.tool_calls
            ]
        serialized.append(entry)
    return serialized


def _parse_tool_args(raw_args: Any) -> dict[str, Any]:
    if isinstance(raw_args, dict):
        return raw_args
    if isinstance(raw_args, str) and raw_args.strip():
        try:
            parsed = json.loads(raw_args)
            return parsed if isinstance(parsed, dict) else {"value": parsed}
        except json.JSONDecodeError:
            return {"raw": raw_args}
    return {}


def _extract_usage(data: dict[str, Any]) -> TokenUsage:
    usage = data.get("usage")
    if not isinstance(usage, dict):
        return TokenUsage()
    return TokenUsage(
        prompt_tokens=usage.get("prompt_tokens"),
        completion_tokens=usage.get("completion_tokens"),
        total_tokens=usage.get("total_tokens"),
    )


class OpenAICompatProvider(BaseAIProvider):
    """Reusable OpenAI Chat Completions adapter parameterized by provider endpoints/headers."""

    def __init__(
        self,
        provider_id: ProviderId,
        display_name: str,
        api_key: str,
        base_url: str,
        default_model_id: str,
        env_var_name: str,
        extra_headers: Optional[dict[str, str]] = None,
        suggested_models: Optional[list[str]] = None,
    ) -> None:
        self.provider_id = provider_id
        self.display_name = display_name
        self._api_key = api_key.strip()
        self._base_url = base_url.rstrip("/")
        self._default_model = default_model_id.strip()
        self._env_var_name = env_var_name
        self._extra_headers = extra_headers or {}
        self._suggested_models = suggested_models or [self._default_model]

    def is_configured(self) -> bool:
        return bool(self._api_key)

    def default_model(self) -> str:
        return self._default_model

    def required_env_vars(self) -> list[str]:
        return [self._env_var_name]

    def _headers(self) -> dict[str, str]:
        return {
            "Authorization": f"Bearer {self._api_key}",
            "Content-Type": "application/json",
            **self._extra_headers,
        }

    def _ensure_configured(self) -> None:
        if not self.is_configured():
            raise AIProviderError(
                message=(
                    f"{self.display_name} API key is not configured. "
                    f"Set {self._env_var_name} in your .env file."
                ),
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
                message=f"Set {self._env_var_name} in .env to enable {self.display_name}.",
                required_env_vars=self.required_env_vars(),
                models=self._suggested_models,
                default_model=self._default_model,
            )

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.get(f"{self._base_url}/models", headers=self._headers())

            if response.status_code in (401, 403):
                return ProviderValidationResult(
                    provider=self.provider_id,
                    configured=True,
                    valid=False,
                    status="invalid_credentials",
                    message=f"{self.display_name} rejected the configured API key (HTTP {response.status_code}).",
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
                    message=f"{self.display_name} validation returned HTTP {response.status_code}.",
                    required_env_vars=self.required_env_vars(),
                    models=self._suggested_models,
                    default_model=self._default_model,
                )

            payload = response.json()
            raw_models = payload.get("data", []) if isinstance(payload, dict) else []
            discovered = [
                str(item["id"])
                for item in raw_models
                if isinstance(item, dict) and item.get("id")
            ]
            models = sorted(discovered)[:50] if discovered else self._suggested_models
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=True,
                status="ready",
                message=f"{self.display_name} credentials validated ({len(models)} models available).",
                required_env_vars=self.required_env_vars(),
                models=models,
                default_model=self._default_model,
            )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=False,
                status="unreachable",
                message=f"Could not reach {self.display_name}: {exc}",
                required_env_vars=self.required_env_vars(),
                models=self._suggested_models,
                default_model=self._default_model,
            )

    def _build_body(
        self,
        messages: list[AIMessage],
        model: str,
        temperature: float,
        max_tokens: int,
        tools: Optional[list[ToolDefinition]],
        stream: bool,
    ) -> dict[str, Any]:
        body: dict[str, Any] = {
            "model": model,
            "messages": _serialize_openai_messages(messages),
            "temperature": temperature,
            "max_tokens": max_tokens,
            "stream": stream,
        }
        if stream:
            body["stream_options"] = {"include_usage": True}
        if tools:
            body["tools"] = [t.to_openai_tool() for t in tools]
            body["tool_choice"] = "auto"
        return body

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
        body = self._build_body(messages, model, temperature, max_tokens, tools, stream=False)

        async def _call() -> AIResponse:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=body,
                )
            if response.status_code >= 400:
                raise classify_http_error(self.provider_id, response.status_code, response.text[:400])

            data = response.json()
            choice = (data.get("choices") or [{}])[0]
            msg = choice.get("message") or {}
            raw_tool_calls = msg.get("tool_calls") or []
            parsed_tools = [
                ToolCall(
                    id=str(tc.get("id") or f"call_{idx}"),
                    name=str((tc.get("function") or {}).get("name", "")),
                    arguments=_parse_tool_args((tc.get("function") or {}).get("arguments")),
                )
                for idx, tc in enumerate(raw_tool_calls)
                if isinstance(tc, dict)
            ]
            return AIResponse(
                content=str(msg.get("content") or ""),
                provider=self.provider_id,
                model=str(data.get("model") or model),
                usage=_extract_usage(data),
                tool_calls=parsed_tools,
                finish_reason=choice.get("finish_reason"),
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
        body = self._build_body(messages, model, temperature, max_tokens, tools, stream=True)

        # Open connection with retry before streaming begins
        client = httpx.AsyncClient(timeout=timeout_seconds)
        try:
            async def _open_stream() -> httpx.Response:
                req = client.build_request(
                    "POST",
                    f"{self._base_url}/chat/completions",
                    headers=self._headers(),
                    json=body,
                )
                resp = await client.send(req, stream=True)
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", errors="replace")
                    await resp.aclose()
                    raise classify_http_error(self.provider_id, resp.status_code, raw[:400])
                return resp

            response = await execute_with_retry(self.provider_id, max_retries, _open_stream)
            tool_accumulators: dict[int, dict[str, str]] = {}
            final_usage: Optional[TokenUsage] = None
            final_reason: Optional[str] = None

            try:
                async for line in response.aiter_lines():
                    if not line or not line.startswith("data:"):
                        continue
                    data_str = line[len("data:") :].strip()
                    if data_str == "[DONE]":
                        break
                    try:
                        chunk_data = json.loads(data_str)
                    except json.JSONDecodeError:
                        continue

                    if isinstance(chunk_data.get("usage"), dict):
                        final_usage = _extract_usage(chunk_data)

                    choices = chunk_data.get("choices") or []
                    if not choices:
                        continue
                    choice = choices[0]
                    if choice.get("finish_reason"):
                        final_reason = choice.get("finish_reason")

                    delta = choice.get("delta") or {}
                    text_delta = delta.get("content")
                    if isinstance(text_delta, str) and text_delta:
                        yield AIStreamChunk(delta=text_delta)

                    for tc in delta.get("tool_calls") or []:
                        if not isinstance(tc, dict):
                            continue
                        idx = int(tc.get("index", 0))
                        acc = tool_accumulators.setdefault(
                            idx,
                            {"id": f"call_{idx}", "name": "", "arguments": ""},
                        )
                        if tc.get("id"):
                            acc["id"] = str(tc["id"])
                        fn = tc.get("function") or {}
                        if fn.get("name"):
                            acc["name"] += str(fn["name"])
                        if fn.get("arguments"):
                            acc["arguments"] += str(fn["arguments"])

                final_tools = [
                    ToolCall(
                        id=acc["id"],
                        name=acc["name"],
                        arguments=_parse_tool_args(acc["arguments"]),
                    )
                    for _, acc in sorted(tool_accumulators.items())
                    if acc["name"]
                ]
                yield AIStreamChunk(
                    tool_calls=final_tools,
                    usage=final_usage,
                    done=True,
                    finish_reason=final_reason,
                )
            finally:
                await response.aclose()
        finally:
            await client.aclose()
