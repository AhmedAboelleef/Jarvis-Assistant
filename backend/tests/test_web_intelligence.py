"""Tests for Phase 11: Web Intelligence (configurable search, SSRF-safe extraction, epistemic grounding, AI tools)."""

from __future__ import annotations

import json
from pathlib import Path

from fastapi.testclient import TestClient
import httpx
import pytest

from app.ai.personality import build_jarvis_system_prompt
from app.ai.types import AIResponse, TokenUsage, ToolCall
from app.core.config import Settings
from app.main import create_app


def _make_web_client(
    tmp_path: Path,
    *,
    tavily_key: str = "",
    brave_key: str = "",
    searxng_url: str = "",
) -> TestClient:
    db_file = tmp_path / "web_test.db"
    log_file = tmp_path / "web_test.log"
    settings = Settings(
        APP_NAME="JARVIS-Web-Test",
        APP_ENV="test",
        APP_VERSION="0.1.0-test",
        DEBUG=True,
        LOG_LEVEL="INFO",
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        CORS_ORIGINS="http://localhost:5173",
        WEB_SEARCH_PROVIDER="tavily",
        WEB_SEARCH_FALLBACK_PROVIDERS="brave,serper,searxng",
        TAVILY_API_KEY=tavily_key,
        BRAVE_SEARCH_API_KEY=brave_key,
        SEARXNG_BASE_URL=searxng_url,
    )
    app = create_app(settings_override=settings)
    return TestClient(app)


def test_unconfigured_search_reports_unavailable_and_never_invents_sources(tmp_path: Path) -> None:
    client = _make_web_client(tmp_path)
    with client:
        status = client.get("/api/v1/web/status")
        assert status.status_code == 200
        assert status.json()["operational"] is False
        assert "unavailable" in status.json()["message"].lower()

        res = client.post("/api/v1/web/search", json={"query": "Latest Python 3.15 release notes"})
        assert res.status_code == 503
        body = res.json()
        assert body["error"]["code"] == "WEB_SEARCH_UNAVAILABLE"
        assert "unavailable" in body["error"]["message"].lower()

        # Verify history logged unavailability without fake sources
        hist = client.get("/api/v1/web/history").json()["history"]
        assert len(hist) == 1
        assert hist[0]["status"] == "unavailable"
        assert hist[0]["sources"] == []


def test_epistemic_prompt_and_ssrf_protection(tmp_path: Path) -> None:
    prompt = build_jarvis_system_prompt(available_tool_names=["web_search", "web_research_question"])
    assert "Retrieved Facts" in prompt
    assert "AI-Generated Reasoning" in prompt
    assert "Unverified Information" in prompt
    assert "Never invent URLs" in prompt

    client = _make_web_client(tmp_path)
    with client:
        # SSRF private/loopback/metadata addresses blocked strictly
        for blocked_url in (
            "http://127.0.0.1:8000/api/v1/pc/session",
            "http://localhost/admin",
            "http://169.254.169.254/latest/meta-data/",
            "http://192.168.1.1/router",
        ):
            r = client.post("/api/v1/web/summarize", json={"url": blocked_url})
            assert r.status_code == 403
            assert r.json()["error"]["code"] == "WEB_SSRF_BLOCKED"

        bad_scheme = client.post("/api/v1/web/summarize", json={"url": "file:///C:/Windows/win.ini"})
        assert bad_scheme.status_code == 400
        assert bad_scheme.json()["error"]["code"] == "WEB_INVALID_URL"


def test_configurable_providers_webpage_summary_research_and_ai_integration(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    def _tavily_transport(request: httpx.Request) -> httpx.Response:
        payload = json.loads(request.content.decode("utf-8"))
        assert payload["days"] == 7
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "FastAPI Official Release Notes",
                        "url": "https://fastapi.tiangolo.com/release-notes/",
                        "content": "FastAPI supports Python 3.13+ type annotations and Pydantic v2.",
                        "published_date": "2026-12-01",
                        "score": 0.96,
                    }
                ]
            },
        )

    def _searxng_transport(request: httpx.Request) -> httpx.Response:
        return httpx.Response(
            200,
            json={
                "results": [
                    {
                        "title": "Python Docs",
                        "url": "https://docs.python.org/3/",
                        "content": "Python 3.15 introduces performance improvements.",
                    }
                ]
            },
        )

    def _page_fetch_transport(request: httpx.Request) -> httpx.Response:
        html = (
            "<html><head><title>FastAPI Docs</title>"
            "<meta name='description' content='Modern Python web framework'>"
            "<script>console.log('ignored');</script></head>"
            "<body><h1>FastAPI</h1>"
            "<p>FastAPI is built on Starlette and Pydantic for high performance APIs.</p>"
            "<p>It validates OpenAPI schemas automatically at runtime.</p>"
            "</body></html>"
        )
        return httpx.Response(200, text=html, headers={"Content-Type": "text/html"})

    client = _make_web_client(
        tmp_path,
        tavily_key="tvly-test-key",
        searxng_url="http://searxng.local.invalid:8080",
    )
    with client:
        web_svc = client.app.state.web_service
        web_svc.providers["tavily"]._transport = httpx.MockTransport(_tavily_transport)
        web_svc.providers["searxng"]._transport = httpx.MockTransport(_searxng_transport)
        web_svc._fetch_transport = httpx.MockTransport(_page_fetch_transport)

        assert client.get("/api/v1/web/status").json()["operational"] is True

        # 1. Search with Tavily
        search_res = client.post(
            "/api/v1/web/search",
            json={"query": "FastAPI release notes", "freshness": "week"},
        )
        assert search_res.status_code == 200
        s_body = search_res.json()
        assert s_body["provider"] == "tavily"
        assert s_body["sources"][0]["url"] == "https://fastapi.tiangolo.com/release-notes/"
        assert "Pydantic v2" in s_body["retrieved_facts"][0]["fact"]

        # 2. Webpage summarization with explicit facts vs reasoning vs unverified
        sum_res = client.post(
            "/api/v1/web/summarize",
            json={"url": "https://fastapi.tiangolo.com/release-notes/"},
        )
        assert sum_res.status_code == 200
        sum_body = sum_res.json()
        assert sum_body["mode"] == "summarize"
        assert any("Starlette" in f["fact"] for f in sum_body["retrieved_facts"])
        assert sum_body["ai_reasoning"] is not None
        assert len(sum_body["unverified_information"]) >= 1

        # 3. Switch configured provider to SearXNG
        cfg_res = client.put("/api/v1/web/config", json={"active_provider": "searxng"})
        assert cfg_res.status_code == 200
        assert cfg_res.json()["active_provider"] == "searxng"

        sx_res = client.post("/api/v1/web/search", json={"query": "Python 3.15"})
        assert sx_res.status_code == 200
        assert sx_res.json()["provider"] == "searxng"
        assert sx_res.json()["sources"][0]["url"] == "https://docs.python.org/3/"

        # 4. Research question + AI conversation tool calling integration
        client.put("/api/v1/ai/config", json={"active_provider": "groq", "fallback_enabled": False})
        groq = client.app.state.ai_service.providers["groq"]
        groq._api_key = "test-groq-key"

        async def fake_groq_chat(messages, model, **kwargs):
            last = messages[-1]
            if last.role == "tool" and last.name == "web_research_question":
                data = json.loads(last.content)
                return AIResponse(
                    content=f"Retrieved Facts from {data['sources'][0]['url']}. AI Reasoning: verified summary.",
                    provider="groq",
                    model=model,
                    usage=TokenUsage(prompt_tokens=20, completion_tokens=15, total_tokens=35),
                )
            return AIResponse(
                content="",
                provider="groq",
                model=model,
                tool_calls=[
                    ToolCall(
                        id="tc_web_1",
                        name="web_research_question",
                        arguments={"question": "What is Python 3.15 status?", "freshness": "week"},
                    )
                ],
            )

        monkeypatch.setattr(groq, "chat", fake_groq_chat)
        chat_res = client.post("/api/v1/ai/chat", json={"message": "Research Python 3.15 status"})
        assert chat_res.status_code == 200
        chat_data = chat_res.json()
        assert "https://docs.python.org/3/" in chat_data["content"]
        assert chat_data["tool_events"][0]["name"] == "web_research_question"
