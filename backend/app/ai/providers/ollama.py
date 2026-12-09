"""Local Ollama API provider adapter."""

from collections.abc import AsyncIterator
import json
from typing import Any, Optional

import httpx

from app.ai.base import BaseAIProvider
from app.ai.http_utils import classify_http_error, execute_with_retry
from app.ai.tools import ToolDefinition
from app.ai.types import (
    AIMessage,
    AIResponse,
    AIStreamChunk,
    ProviderId,
    ProviderValidationResult,
    TokenUsage,
    ToolCall,
)


def _serialize_ollama_messages(messages: list[AIMessage]) -> list[dict[str, Any]]:
    serialized: list[dict[str, Any]] = []
    for msg in messages:
        entry: dict[str, Any] = {"role": msg.role, "content": msg.content}
        if msg.role == "assistant" and msg.tool_calls:
            entry["tool_calls"] = [
                {
                    "function": {
                        "name": tc.name,
                        "arguments": tc.arguments,
                    }
                }
                for tc in msg.tool_calls
            ]
        serialized.append(entry)
    return serialized


def _extract_ollama_usage(payload: dict[str, Any]) -> TokenUsage:
    prompt_tokens = payload.get("prompt_eval_count")
    completion_tokens = payload.get("eval_count")
    if prompt_tokens is None and completion_tokens is None:
        return TokenUsage()
    total = (prompt_tokens or 0) + (completion_tokens or 0)
    return TokenUsage(
        prompt_tokens=prompt_tokens,
        completion_tokens=completion_tokens,
        total_tokens=total,
    )


def _parse_ollama_tools(raw_tools: Any) -> list[ToolCall]:
    if not isinstance(raw_tools, list):
        return []
    parsed: list[ToolCall] = []
    for idx, tc in enumerate(raw_tools):
        if not isinstance(tc, dict):
            continue
        fn = tc.get("function") or {}
        args = fn.get("arguments")
        if isinstance(args, str):
            try:
                args = json.loads(args)
            except json.JSONDecodeError:
                args = {"raw": args}
        parsed.append(
            ToolCall(
                id=f"ollama_call_{idx}",
                name=str(fn.get("name", "")),
                arguments=args if isinstance(args, dict) else {},
            )
        )
    return [t for t in parsed if t.name]


class OllamaProvider(BaseAIProvider):
    """Local Ollama daemon adapter (/api/tags & /api/chat NDJSON)."""

    provider_id: ProviderId = "ollama"
    display_name = "Ollama (Local)"
    requires_api_key = False

    def __init__(self, settings) -> None:
        self._base_url = settings.ollama_base_url.rstrip("/")
        self._default_model = settings.ollama_default_model.strip()

    def is_configured(self) -> bool:
        return bool(self._base_url)

    def default_model(self) -> str:
        return self._default_model

    def required_env_vars(self) -> list[str]:
        return ["OLLAMA_BASE_URL"]

    async def validate(self, timeout_seconds: float = 5.0) -> ProviderValidationResult:
        if not self._base_url:
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=False,
                valid=False,
                status="missing_credentials",
                message="Set OLLAMA_BASE_URL in .env to enable Ollama.",
                required_env_vars=self.required_env_vars(),
                models=[self._default_model],
                default_model=self._default_model,
            )

        try:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.get(f"{self._base_url}/api/tags")

            if response.status_code >= 400:
                return ProviderValidationResult(
                    provider=self.provider_id,
                    configured=True,
                    valid=False,
                    status="error",
                    message=f"Ollama daemon returned HTTP {response.status_code}.",
                    required_env_vars=self.required_env_vars(),
                    models=[self._default_model],
                    default_model=self._default_model,
                )

            payload = response.json()
            raw_models = payload.get("models", []) if isinstance(payload, dict) else []
            models = [
                str(m["name"])
                for m in raw_models
                if isinstance(m, dict) and m.get("name")
            ]
            if not models:
                return ProviderValidationResult(
                    provider=self.provider_id,
                    configured=True,
                    valid=True,
                    status="ready",
                    message=(
                        f"Ollama reachable at {self._base_url}, but no local models installed. "
                        f"Run `ollama pull {self._default_model}`."
                    ),
                    required_env_vars=self.required_env_vars(),
                    models=[self._default_model],
                    default_model=self._default_model,
                )

            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=True,
                status="ready",
                message=f"Ollama reachable at {self._base_url} ({len(models)} local models).",
                required_env_vars=self.required_env_vars(),
                models=models,
                default_model=models[0] if self._default_model not in models else self._default_model,
            )
        except (httpx.TimeoutException, httpx.RequestError) as exc:
            return ProviderValidationResult(
                provider=self.provider_id,
                configured=True,
                valid=False,
                status="unreachable",
                message=f"Ollama daemon unreachable at {self._base_url}: {exc}",
                required_env_vars=self.required_env_vars(),
                models=[self._default_model],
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
            "messages": _serialize_ollama_messages(messages),
            "stream": stream,
            "options": {
                "temperature": temperature,
                "num_predict": max_tokens,
            },
        }
        if tools:
            body["tools"] = [t.to_openai_tool() for t in tools]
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
        body = self._build_body(messages, model, temperature, max_tokens, tools, stream=False)

        async def _call() -> AIResponse:
            async with httpx.AsyncClient(timeout=timeout_seconds) as client:
                response = await client.post(f"{self._base_url}/api/chat", json=body)
                if response.status_code == 400 and tools and "does not support tools" in response.text.lower():
                    fallback_body = self._build_body(messages, model, temperature, max_tokens, None, stream=False)
                    response = await client.post(f"{self._base_url}/api/chat", json=fallback_body)

            if response.status_code >= 400:
                raise classify_http_error(self.provider_id, response.status_code, response.text[:400])

            data = response.json()
            msg = data.get("message") or {}
            return AIResponse(
                content=str(msg.get("content") or ""),
                provider=self.provider_id,
                model=str(data.get("model") or model),
                usage=_extract_ollama_usage(data),
                tool_calls=_parse_ollama_tools(msg.get("tool_calls")),
                finish_reason=data.get("done_reason"),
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
        body = self._build_body(messages, model, temperature, max_tokens, tools, stream=True)
        client = httpx.AsyncClient(timeout=timeout_seconds)

        try:
            async def _open_stream() -> httpx.Response:
                req = client.build_request("POST", f"{self._base_url}/api/chat", json=body)
                resp = await client.send(req, stream=True)
                if resp.status_code == 400 and tools:
                    raw = (await resp.aread()).decode("utf-8", errors="replace")
                    await resp.aclose()
                    if "does not support tools" in raw.lower():
                        no_tools = self._build_body(messages, model, temperature, max_tokens, None, stream=True)
                        req2 = client.build_request("POST", f"{self._base_url}/api/chat", json=no_tools)
                        resp = await client.send(req2, stream=True)
                    else:
                        raise classify_http_error(self.provider_id, 400, raw[:400])
                if resp.status_code >= 400:
                    raw = (await resp.aread()).decode("utf-8", errors="replace")
                    await resp.aclose()
                    raise classify_http_error(self.provider_id, resp.status_code, raw[:400])
                return resp

            response = await execute_with_retry(self.provider_id, max_retries, _open_stream)
            collected_tools: list[ToolCall] = []
            final_usage: Optional[TokenUsage] = None
            final_reason: Optional[str] = None

            try:
                async for line in response.aiter_lines():
                    if not line.strip():
                        continue
                    try:
                        data = json.loads(line)
                    except json.JSONDecodeError:
                        continue

                    msg = data.get("message") or {}
                    delta = msg.get("content")
                    if isinstance(delta, str) and delta:
                        yield AIStreamChunk(delta=delta)

                    tool_calls = _parse_ollama_tools(msg.get("tool_calls"))
                    if tool_calls:
                        collected_tools.extend(tool_calls)

                    if data.get("done"):
                        final_usage = _extract_ollama_usage(data)
                        final_reason = data.get("done_reason")
                        break

                yield AIStreamChunk(
                    tool_calls=collected_tools,
                    usage=final_usage,
                    done=True,
                    finish_reason=final_reason,
                )
            finally:
                await response.aclose()
        finally:
            await client.aclose()
