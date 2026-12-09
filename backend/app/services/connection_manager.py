"""WebSocket connection registry and broadcasting service."""

from datetime import datetime, timezone
import logging
from typing import Any
from uuid import uuid4

from fastapi import WebSocket

logger = logging.getLogger("jarvis.ws")


class ConnectionManager:
    """Manages active WebSocket client connections for real-time messaging."""

    def __init__(self) -> None:
        self._connections: dict[str, WebSocket] = {}

    @property
    def active_count(self) -> int:
        """Return number of currently connected WebSocket clients."""
        return len(self._connections)

    @property
    def client_ids(self) -> list[str]:
        """Return list of connected client IDs."""
        return list(self._connections.keys())

    async def connect(self, websocket: WebSocket) -> str:
        """Accept an incoming WebSocket and register a unique client ID."""
        await websocket.accept()
        client_id = uuid4().hex[:12]
        self._connections[client_id] = websocket
        logger.info("WebSocket client connected: %s (active=%d)", client_id, self.active_count)
        return client_id

    def disconnect(self, client_id: str) -> None:
        """Remove a disconnected client from the registry."""
        removed = self._connections.pop(client_id, None)
        if removed is not None:
            logger.info("WebSocket client disconnected: %s (active=%d)", client_id, self.active_count)

    async def send_personal_json(self, client_id: str, payload: dict[str, Any]) -> bool:
        """Send a JSON message to a specific connected client."""
        websocket = self._connections.get(client_id)
        if websocket is None:
            return False
        try:
            await websocket.send_json(payload)
            return True
        except Exception:
            logger.warning("Failed sending message to WebSocket client %s; removing", client_id)
            self.disconnect(client_id)
            return False

    async def broadcast_json(self, payload: dict[str, Any], exclude_client_id: str | None = None) -> int:
        """Broadcast a JSON payload to all active clients, pruning stale connections."""
        delivered = 0
        stale_clients: list[str] = []

        for cid, websocket in list(self._connections.items()):
            if exclude_client_id and cid == exclude_client_id:
                continue
            try:
                await websocket.send_json(payload)
                delivered += 1
            except Exception:
                logger.warning("Stale WebSocket connection detected during broadcast: %s", cid)
                stale_clients.append(cid)

        for cid in stale_clients:
            self.disconnect(cid)

        return delivered

    @staticmethod
    def build_event(event_type: str, data: dict[str, Any]) -> dict[str, Any]:
        """Construct a standardized WebSocket JSON envelope."""
        return {
            "type": event_type,
            "data": data,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }
