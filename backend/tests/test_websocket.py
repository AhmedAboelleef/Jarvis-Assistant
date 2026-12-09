"""Tests for real-time WebSocket connectivity and message handling."""

from fastapi.testclient import TestClient


def test_websocket_welcome_ping_echo_and_error_handling(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws:
        welcome = ws.receive_json()
        assert welcome["type"] == "system.welcome"
        assert "client_id" in welcome["data"]
        assert welcome["data"]["active_connections"] == 1

        ws.send_json({"type": "ping"})
        pong = ws.receive_json()
        assert pong["type"] == "pong"
        assert pong["data"]["client_id"] == welcome["data"]["client_id"]

        ws.send_json({"type": "echo", "payload": {"hello": "jarvis"}})
        echo = ws.receive_json()
        assert echo["type"] == "echo.reply"
        assert echo["data"]["payload"] == {"hello": "jarvis"}

        ws.send_text("not-valid-json")
        err = ws.receive_json()
        assert err["type"] == "error"
        assert "Invalid JSON" in err["data"]["message"]


def test_websocket_broadcast_between_two_clients(client: TestClient) -> None:
    with client.websocket_connect("/ws") as ws1:
        _ = ws1.receive_json()  # welcome
        with client.websocket_connect("/ws") as ws2:
            _ = ws2.receive_json()  # welcome
            clients_update = ws1.receive_json()
            assert clients_update["type"] == "system.clients"
            assert clients_update["data"]["active_connections"] == 2

            ws1.send_json({"type": "broadcast", "message": "System online"})
            msg1 = ws1.receive_json()
            msg2 = ws2.receive_json()
            assert msg1["type"] == "broadcast.message"
            assert msg2["type"] == "broadcast.message"
            assert msg1["data"]["message"] == "System online"
            assert msg2["data"]["message"] == "System online"
