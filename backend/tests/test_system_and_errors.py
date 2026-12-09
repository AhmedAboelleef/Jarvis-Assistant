"""Tests for system endpoints, SQLite persistence, and structured error handling."""

from fastapi.testclient import TestClient


def test_system_info_returns_runtime_metadata(client: TestClient) -> None:
    response = client.get("/api/v1/system/info")
    assert response.status_code == 200
    data = response.json()

    assert data["app_name"] == "JARVIS-Test"
    assert data["environment"] == "test"
    assert "python_version" in data
    assert "platform" in data
    assert data["active_ws_clients"] == 0


def test_startup_event_persisted_and_new_event_created(client: TestClient) -> None:
    initial_res = client.get("/api/v1/system/events")
    assert initial_res.status_code == 200
    initial_events = initial_res.json()
    assert any(evt["event_type"] == "system.startup" for evt in initial_events)

    create_res = client.post(
        "/api/v1/system/events",
        json={
            "event_type": "diagnostic.check",
            "source": "pytest",
            "message": "Persisted diagnostic check",
            "metadata": {"ok": True},
        },
    )
    assert create_res.status_code == 201
    created = create_res.json()
    assert created["event_type"] == "diagnostic.check"
    assert created["source"] == "pytest"
    assert created["metadata"] == {"ok": True}

    after_res = client.get("/api/v1/system/events?limit=5")
    assert after_res.status_code == 200
    assert any(evt["id"] == created["id"] for evt in after_res.json())


def test_validation_error_returns_structured_envelope(client: TestClient) -> None:
    response = client.post(
        "/api/v1/system/events",
        json={"event_type": "", "message": ""},
    )
    assert response.status_code == 422
    body = response.json()
    assert body["error"]["code"] == "VALIDATION_ERROR"
    assert body["error"]["message"] == "Request validation failed"
    assert "timestamp" in body


def test_unknown_route_returns_structured_http_error(client: TestClient) -> None:
    response = client.get("/api/v1/nonexistent")
    assert response.status_code == 404
    body = response.json()
    assert body["error"]["code"] == "HTTP_ERROR"
