"""Tests for health check API endpoints."""

from fastapi.testclient import TestClient


def test_health_v1_returns_healthy_status(client: TestClient) -> None:
    response = client.get("/api/v1/health")
    assert response.status_code == 200
    data = response.json()

    assert data["status"] == "healthy"
    assert data["app_name"] == "JARVIS-Test"
    assert data["environment"] == "test"
    assert data["database"]["status"] == "connected"
    assert data["database"]["dialect"] == "sqlite"
    assert isinstance(data["database"]["latency_ms"], float)
    assert data["websocket"]["active_connections"] == 0


def test_root_health_alias_returns_healthy_status(client: TestClient) -> None:
    response = client.get("/health")
    assert response.status_code == 200
    assert response.json()["status"] == "healthy"
