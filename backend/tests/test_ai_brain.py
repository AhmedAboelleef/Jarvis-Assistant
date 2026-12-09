"""Comprehensive tests for Phase 3 AI Brain: providers, streaming, fallback, tools, and usage."""

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai.personality import build_jarvis_system_prompt
from app.ai.types import AIMessage, AIProviderError, AIResponse, AIStreamChunk, TokenUsage, ToolCall
from app.core.config import Settings
from app.main import create_app


@pytest.fixture()
def ai_client(tmp_path: Path):
    """TestClient with isolated SQLite DB and explicit empty provider keys unless set."""
    db_file = tmp_path / "ai_test.db"
    log_file = tmp_path / "ai_test.log"
    test_settings = Settings(
        APP_NAME="JARVIS-AI-Test",
        APP_ENV="test",
        DEBUG=True,
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        AI_DEFAULT_PROVIDER="gemini",
        AI_FALLBACK_PROVIDERS="groq,openrouter,ollama",
        AI_TIMEOUT_SECONDS=5.0,
        AI_MAX_RETRIES=1,
        GEMINI_API_KEY="",
        GROQ_API_KEY="",
        OPENROUTER_API_KEY="",
        OLLAMA_BASE_URL="http://127.0.0.1:11434",
    )
    app = create_app(settings_override=test_settings)
    with TestClient(app) as client:
        yield client, app


def test_jarvis_personality_supports_english_arabic_and_egyptian() -> None:
    prompt = build_jarvis_system_prompt(["get_current_datetime", "get_system_health"])
    assert "English" in prompt
    assert "العربية الفصحى" in prompt
    assert "العامية المصرية" in prompt
    assert "get_current_datetime" in prompt


def test_ai_config_and_unconfigured_provider_validation(ai_client) -> None:
    client, _ = ai_client

    cfg_res = client.get("/api/v1/ai/config")
    assert cfg_res.status_code == 200
    cfg = cfg_res.json()
    assert cfg["active_provider"] == "gemini"
    assert len(cfg["providers"]) == 4

    # Validate missing API key for Gemini
    val_res = client.post("/api/v1/ai/providers/gemini/validate")
    assert val_res.status_code == 200
    val = val_res.json()
    assert val["configured"] is False
    assert val["valid"] is False
    assert val["status"] == "missing_credentials"
    assert "GEMINI_API_KEY" in val["required_env_vars"]

    # Update active provider & model and verify persistence
    put_res = client.put(
        "/api/v1/ai/config",
        json={
            "active_provider": "groq",
            "active_model": "llama-3.1-8b-instant",
            "temperature": 0.4,
            "fallback_enabled": True,
        },
    )
    assert put_res.status_code == 200
    updated = put_res.json()
    assert updated["active_provider"] == "groq"
    assert updated["active_model"] == "llama-3.1-8b-instant"
    assert updated["temperature"] == 0.4


def test_chat_and_stream_return_clear_configuration_error_when_no_provider_available(
    ai_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, app = ai_client

    # Make Ollama unreachable so all 4 providers fail honestly
    async def unreachable_ollama(*args, **kwargs):
        raise AIProviderError(
            "Ollama daemon unreachable",
            provider="ollama",
            error_code="CONNECTION_ERROR",
            retryable=True,
        )

    async def unreachable_ollama_stream(*args, **kwargs):
        if False:
            yield AIStreamChunk()
        raise AIProviderError(
            "Ollama daemon unreachable",
            provider="ollama",
            error_code="CONNECTION_ERROR",
            retryable=True,
        )

    monkeypatch.setattr(app.state.ai_service.providers["ollama"], "chat", unreachable_ollama)
    monkeypatch.setattr(
        app.state.ai_service.providers["ollama"],
        "stream_chat",
        unreachable_ollama_stream,
    )

    chat_res = client.post("/api/v1/ai/chat", json={"message": "Hello JARVIS"})
    assert chat_res.status_code == 503
    body = chat_res.json()
    assert body["error"]["code"] == "AI_PROVIDER_UNAVAILABLE"
    assert "GEMINI_API_KEY" in body["error"]["message"]

    stream_res = client.post("/api/v1/ai/chat/stream", json={"message": "ازيك يا جارفيس؟"})
    assert stream_res.status_code == 200
    assert "event: error" in stream_res.text
    assert "AI_PROVIDER_UNAVAILABLE" in stream_res.text


def test_provider_fallback_context_tools_and_usage_tracking(
    ai_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, app = ai_client
    groq_provider = app.state.ai_service.providers["groq"]
    groq_provider._api_key = "test-groq-key"  # Test-only dummy token for mocked provider

    seen_calls: list[list[AIMessage]] = []

    async def fake_groq_chat(messages, model, **kwargs):
        seen_calls.append(messages)
        # First turn without tool output yet: request get_system_health tool
        if not any(m.role == "tool" for m in messages):
            return AIResponse(
                content="",
                provider="groq",
                model=model,
                usage=TokenUsage(prompt_tokens=20, completion_tokens=10, total_tokens=30),
                tool_calls=[ToolCall(id="call_1", name="get_system_health", arguments={})],
            )
        return AIResponse(
            content="All systems nominal, sir. SQLite is connected.",
            provider="groq",
            model=model,
            usage=TokenUsage(prompt_tokens=40, completion_tokens=12, total_tokens=52),
        )

    monkeypatch.setattr(groq_provider, "chat", fake_groq_chat)

    # Primary is gemini (unconfigured), so it must fall back to groq and execute tool!
    res1 = client.post("/api/v1/ai/chat", json={"message": "Check system health"})
    assert res1.status_code == 200
    data1 = res1.json()
    assert data1["provider"] == "groq"
    assert data1["fallback_used"] is True
    assert data1["content"] == "All systems nominal, sir. SQLite is connected."
    assert len(data1["tool_events"]) == 1
    assert data1["tool_events"][0]["name"] == "get_system_health"
    assert data1["usage"]["total_tokens"] == 82

    # Second turn in same conversation must preserve prior context
    conv_id = data1["conversation_id"]
    res2 = client.post(
        "/api/v1/ai/chat",
        json={"conversation_id": conv_id, "message": "تمام، شكرا"},
    )
    assert res2.status_code == 200
    assert any(m.role == "assistant" and "SQLite is connected" in m.content for m in seen_calls[-1])

    # Verify conversation history & usage summary endpoints
    conv_res = client.get(f"/api/v1/ai/conversations/{conv_id}")
    assert conv_res.status_code == 200
    assert len(conv_res.json()["messages"]) == 4

    usage_res = client.get("/api/v1/ai/usage")
    assert usage_res.status_code == 200
    assert usage_res.json()["total_tokens"] >= 164


def test_streaming_sse_emits_meta_delta_and_done(
    ai_client, monkeypatch: pytest.MonkeyPatch
) -> None:
    client, app = ai_client
    client.put("/api/v1/ai/config", json={"active_provider": "gemini"})
    gemini = app.state.ai_service.providers["gemini"]
    gemini._api_key = "test-gemini-key"

    async def fake_stream_chat(messages, model, **kwargs):
        yield AIStreamChunk(delta="أهلاً ")
        yield AIStreamChunk(delta="بك يا فندم.")
        yield AIStreamChunk(
            usage=TokenUsage(prompt_tokens=15, completion_tokens=8, total_tokens=23),
            done=True,
        )

    monkeypatch.setattr(gemini, "stream_chat", fake_stream_chat)

    res = client.post("/api/v1/ai/chat/stream", json={"message": "أهلاً يا جارفيس"})
    assert res.status_code == 200
    assert "event: meta" in res.text
    assert "event: delta" in res.text
    assert "event: done" in res.text
    assert "أهلاً " in res.text


def test_http_retry_and_provider_validation_via_mock_transport(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    db_file = tmp_path / "retry.db"
    settings = Settings(
        LOG_FILE=str(tmp_path / "retry.log"),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        GROQ_API_KEY="test-groq-key",
        AI_MAX_RETRIES=2,
    )
    app = create_app(settings_override=settings)

    call_count = 0

    def handler(request: httpx.Request) -> httpx.Response:
        nonlocal call_count
        call_count += 1
        if request.url.path.endswith("/models"):
            return httpx.Response(200, json={"data": [{"id": "llama-3.3-70b-versatile"}]})
        if call_count == 1:
            return httpx.Response(503, text="Temporary overload")
        return httpx.Response(
            200,
            json={
                "model": "llama-3.3-70b-versatile",
                "choices": [{"message": {"content": "Recovered after retry"}, "finish_reason": "stop"}],
                "usage": {"prompt_tokens": 10, "completion_tokens": 5, "total_tokens": 15},
            },
        )

    transport = httpx.MockTransport(handler)
    real_async_client = httpx.AsyncClient

    def patched_client(*args, **kwargs):
        kwargs["transport"] = transport
        return real_async_client(*args, **kwargs)

    monkeypatch.setattr(httpx, "AsyncClient", patched_client)

    with TestClient(app) as client:
        # Validate Groq with mocked /models endpoint
        val = client.post("/api/v1/ai/providers/groq/validate")
        assert val.status_code == 200
        assert val.json()["valid"] is True
        assert "llama-3.3-70b-versatile" in val.json()["models"]

        # Chat retries once on 503 then succeeds
        client.put("/api/v1/ai/config", json={"active_provider": "groq"})
        chat = client.post("/api/v1/ai/chat", json={"message": "Ping"})
        assert chat.status_code == 200
        assert chat.json()["content"] == "Recovered after retry"
        assert call_count >= 2
