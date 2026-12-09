"""WebSocket endpoint for real-time client/server communication."""

import json
import logging

from fastapi import APIRouter, WebSocket, WebSocketDisconnect

from app.services.connection_manager import ConnectionManager

logger = logging.getLogger("jarvis.ws")
router = APIRouter(tags=["WebSocket"])


@router.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket) -> None:
    """Handle real-time WebSocket connections, heartbeats, and broadcasts."""
    ws_manager: ConnectionManager = websocket.app.state.ws_manager
    client_id = await ws_manager.connect(websocket)

    try:
        await ws_manager.send_personal_json(
            client_id,
            ws_manager.build_event(
                "system.welcome",
                {
                    "client_id": client_id,
                    "active_connections": ws_manager.active_count,
                    "message": "Connected to JARVIS foundation WebSocket",
                },
            ),
        )
        await ws_manager.broadcast_json(
            ws_manager.build_event(
                "system.clients",
                {"active_connections": ws_manager.active_count},
            ),
            exclude_client_id=client_id,
        )

        while True:
            raw_text = await websocket.receive_text()
            try:
                message = json.loads(raw_text)
            except json.JSONDecodeError:
                await ws_manager.send_personal_json(
                    client_id,
                    ws_manager.build_event(
                        "error",
                        {"message": "Invalid JSON payload"},
                    ),
                )
                continue

            if not isinstance(message, dict) or "type" not in message:
                await ws_manager.send_personal_json(
                    client_id,
                    ws_manager.build_event(
                        "error",
                        {"message": "Message must be a JSON object with a 'type' field"},
                    ),
                )
                continue

            msg_type = str(message.get("type", "")).strip()

            if msg_type == "ping":
                await ws_manager.send_personal_json(
                    client_id,
                    ws_manager.build_event(
                        "pong",
                        {
                            "client_id": client_id,
                            "active_connections": ws_manager.active_count,
                        },
                    ),
                )
            elif msg_type == "echo":
                await ws_manager.send_personal_json(
                    client_id,
                    ws_manager.build_event(
                        "echo.reply",
                        {
                            "client_id": client_id,
                            "payload": message.get("payload"),
                        },
                    ),
                )
            elif msg_type == "broadcast":
                text = str(message.get("message", "")).strip()
                if not text:
                    await ws_manager.send_personal_json(
                        client_id,
                        ws_manager.build_event(
                            "error",
                            {"message": "Broadcast 'message' cannot be empty"},
                        ),
                    )
                    continue

                await ws_manager.broadcast_json(
                    ws_manager.build_event(
                        "broadcast.message",
                        {
                            "sender_id": client_id,
                            "message": text,
                        },
                    )
                )
            else:
                await ws_manager.send_personal_json(
                    client_id,
                    ws_manager.build_event(
                        "error",
                        {"message": f"Unsupported message type: {msg_type}"},
                    ),
                )
    except WebSocketDisconnect:
        logger.debug("WebSocketDisconnect received for %s", client_id)
    finally:
        ws_manager.disconnect(client_id)
        await ws_manager.broadcast_json(
            ws_manager.build_event(
                "system.clients",
                {"active_connections": ws_manager.active_count},
            )
        )
