from __future__ import annotations

import asyncio
import json
from typing import Any, Dict, Set
from fastapi import WebSocket

from app.core.logging import logger


class WebSocketManager:
    """Broadcasts real-time job progress and status updates to connected Electron/React clients."""

    def __init__(self) -> None:
        self._connections: Set[WebSocket] = set()
        self._loop: asyncio.AbstractEventLoop | None = None

    def set_loop(self, loop: asyncio.AbstractEventLoop) -> None:
        self._loop = loop

    async def connect(self, websocket: WebSocket) -> None:
        await websocket.accept()
        self._connections.add(websocket)
        logger.debug("WebSocket client connected (%d total)", len(self._connections))

    def disconnect(self, websocket: WebSocket) -> None:
        self._connections.discard(websocket)
        logger.debug("WebSocket client disconnected (%d total)", len(self._connections))

    async def broadcast(self, event: str, payload: Dict[str, Any]) -> None:
        if not self._connections:
            return
        message = json.dumps({"event": event, "data": payload})
        stale: list[WebSocket] = []
        for ws in list(self._connections):
            try:
                await ws.send_text(message)
            except Exception:
                stale.append(ws)
        for ws in stale:
            self._connections.discard(ws)

    def broadcast_threadsafe(self, event: str, payload: Dict[str, Any]) -> None:
        if self._loop and self._loop.is_running():
            asyncio.run_coroutine_threadsafe(self.broadcast(event, payload), self._loop)


ws_manager = WebSocketManager()
