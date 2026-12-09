"""Tests for Phase 4 Memory System: CRUD, deduplication, SecretGuard, vector search, AI injection, and restart persistence."""

from pathlib import Path

from fastapi.testclient import TestClient
import pytest

from app.ai.types import AIMessage, AIResponse, TokenUsage
from app.core.config import Settings
from app.main import create_app


def _make_settings(tmp_path: Path) -> Settings:
    db_file = tmp_path / "memory_test.db"
    vec_file = tmp_path / "memory_vectors.db"
    log_file = tmp_path / "memory_test.log"
    return Settings(
        APP_NAME="JARVIS-Memory-Test",
        APP_ENV="test",
        DEBUG=True,
        LOG_FILE=str(log_file),
        DATABASE_URL=f"sqlite:///{db_file.as_posix()}",
        MEMORY_ENABLED=True,
        MEMORY_SEMANTIC_ENABLED=True,
        MEMORY_VECTOR_DB_PATH=str(vec_file),
        MEMORY_MAX_CONTEXT_ITEMS=6,
        GROQ_API_KEY="test-groq-key",
        AI_DEFAULT_PROVIDER="groq",
    )


def test_memory_crud_deduplication_search_and_delete(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        # 1. Save preference, approved fact, and project info
        r1 = client.post(
            "/api/v1/memory",
            json={
                "category": "preference",
                "memory_key": "response_style",
                "content": "User prefers concise technical explanations in English or Egyptian Arabic.",
                "tags": ["style", "language"],
                "importance": 8,
            },
        )
        assert r1.status_code == 201
        assert r1.json()["action"] == "created"
        pref_id = r1.json()["memory"]["id"]

        r2 = client.post(
            "/api/v1/memory",
            json={
                "category": "project",
                "content": "JARVIS uses FastAPI, SQLite, React, TypeScript, and Tailwind CSS.",
                "tags": ["jarvis", "architecture"],
                "importance": 9,
            },
        )
        assert r2.status_code == 201
        proj_id = r2.json()["memory"]["id"]

        r3 = client.post(
            "/api/v1/memory",
            json={
                "category": "fact",
                "content": "Ahmed lives in Cairo and prefers practical production code.",
                "approved": True,
                "importance": 7,
            },
        )
        assert r3.status_code == 201

        # 2. Avoid duplicate memories (exact hash & key upsert)
        dup_res = client.post(
            "/api/v1/memory",
            json={
                "category": "project",
                "content": "  jarvis uses fastapi, sqlite, react, typescript, and tailwind css. ",
                "importance": 9,
            },
        )
        assert dup_res.status_code == 201
        assert dup_res.json()["deduplicated"] is True
        assert dup_res.json()["memory"]["id"] == proj_id

        upsert_res = client.post(
            "/api/v1/memory",
            json={
                "category": "preference",
                "memory_key": "response_style",
                "content": "User prefers concise, direct answers in Egyptian Arabic or English.",
                "importance": 9,
            },
        )
        assert upsert_res.status_code == 201
        assert upsert_res.json()["action"] == "updated"
        assert upsert_res.json()["memory"]["id"] == pref_id

        # Only 3 memories exist despite 5 saves
        all_memories = client.get("/api/v1/memory").json()
        assert len(all_memories) == 3

        # 3. Search memories (hybrid lexical + local vector DB)
        search_res = client.get("/api/v1/memory/search", params={"q": "FastAPI SQLite"})
        assert search_res.status_code == 200
        hits = search_res.json()
        assert len(hits) >= 1
        assert hits[0]["id"] == proj_id
        assert hits[0]["relevance_score"] > 0

        # 4. Update existing memory by ID
        upd = client.put(
            f"/api/v1/memory/{proj_id}",
            json={"content": "JARVIS runs FastAPI + SQLite + local vector search + React HUD."},
        )
        assert upd.status_code == 200
        assert "local vector search" in upd.json()["content"]

        # 5. Delete memory
        del_res = client.delete(f"/api/v1/memory/{proj_id}")
        assert del_res.status_code == 204
        assert len(client.get("/api/v1/memory").json()) == 2


def test_secret_guard_rejects_api_keys_passwords_and_tokens(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    with TestClient(app) as client:
        cases = [
            {"category": "fact", "content": "My Gemini key is AIzaSyD1234567890ABCDEFGHIJKLMN"},
            {"category": "fact", "content": "OpenRouter token sk-or-v1-1234567890abcdef1234567890"},
            {"category": "fact", "content": "Groq key gsk_abcdefghijklmnopqrstuvwxyz1234"},
            {"category": "preference", "content": "password = SuperSecretPassword123"},
            {"category": "preference", "memory_key": "api_key", "content": "some value"},
            {"category": "fact", "content": "كلمة السر: SecretPass9988"},
        ]

        for payload in cases:
            res = client.post("/api/v1/memory", json=payload)
            assert res.status_code == 400
            assert res.json()["error"]["code"] == "SECRET_NOT_ALLOWED"

        assert client.get("/api/v1/memory").json() == []


def test_memory_retrieval_injects_context_and_respects_enable_disable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch
) -> None:
    settings = _make_settings(tmp_path)
    app = create_app(settings_override=settings)

    captured_system_prompts: list[str] = []

    async def fake_groq_chat(messages: list[AIMessage], model: str, **kwargs) -> AIResponse:
        sys_msg = next((m.content for m in messages if m.role == "system"), "")
        captured_system_prompts.append(sys_msg)
        return AIResponse(
            content="Understood.",
            provider="groq",
            model=model,
            usage=TokenUsage(prompt_tokens=10, completion_tokens=5, total_tokens=15),
        )

    monkeypatch.setattr(app.state.ai_service.providers["groq"], "chat", fake_groq_chat)

    with TestClient(app) as client:
        client.post(
            "/api/v1/memory",
            json={
                "category": "project",
                "content": "Workspace codebase is located in Jarvis repository using Python 3.15.",
                "importance": 8,
            },
        )

        # Enabled: system prompt must include retrieved memory
        res_on = client.post("/api/v1/ai/chat", json={"message": "What Python version does Jarvis use?"})
        assert res_on.status_code == 200
        assert "Long-Term Memory Context" in captured_system_prompts[-1]
        assert "Python 3.15" in captured_system_prompts[-1]

        # Disable memory setting -> system prompt must NOT inject memories
        toggle_off = client.put("/api/v1/memory/settings", json={"memory_enabled": False})
        assert toggle_off.status_code == 200
        assert toggle_off.json()["memory_enabled"] is False

        res_off = client.post("/api/v1/ai/chat", json={"message": "What Python version does Jarvis use?"})
        assert res_off.status_code == 200
        assert "Long-Term Memory Context" not in captured_system_prompts[-1]
        assert "Python 3.15" not in captured_system_prompts[-1]


def test_memory_persists_across_application_restart(tmp_path: Path) -> None:
    settings = _make_settings(tmp_path)

    # First application lifecycle
    app1 = create_app(settings_override=settings)
    with TestClient(app1) as client1:
        save_res = client1.post(
            "/api/v1/memory",
            json={
                "category": "preference",
                "memory_key": "greeting_lang",
                "content": "Greet the user warmly in Egyptian Arabic when appropriate.",
                "importance": 9,
            },
        )
        assert save_res.status_code == 201
        saved_id = save_res.json()["memory"]["id"]

        client1.put("/api/v1/memory/settings", json={"max_context_items": 4})

    # Second brand-new application instance pointing to the same SQLite + vector files
    app2 = create_app(settings_override=settings)
    with TestClient(app2) as client2:
        listed = client2.get("/api/v1/memory").json()
        assert len(listed) == 1
        assert listed[0]["id"] == saved_id
        assert "Egyptian Arabic" in listed[0]["content"]

        cfg = client2.get("/api/v1/memory/settings").json()
        assert cfg["memory_enabled"] is True
        assert cfg["max_context_items"] == 4
        assert cfg["vector_index_count"] == 1

        # Vector semantic search still works after restart
        hits = client2.get("/api/v1/memory/search", params={"q": "Egyptian Arabic greeting"}).json()
        assert len(hits) == 1
        assert hits[0]["id"] == saved_id
