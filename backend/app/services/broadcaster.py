"""
services/broadcaster.py - WebSocket hub (state replication to dashboards).

Every connected dashboard is one replica. When state changes, the tracking
service calls hub.publish(...) and every replica receives the same message, so
all screens converge on the same state (eventual consistency, Week 10).
"""
import asyncio
import json
import logging

from fastapi import WebSocket

log = logging.getLogger("sarlink.ws")


class Hub:
    def __init__(self) -> None:
        self._clients: dict[WebSocket, str] = {}  # socket -> username

    @property
    def count(self) -> int:
        return len(self._clients)

    def clients(self) -> list[str]:
        return list(self._clients.values())

    async def connect(self, ws: WebSocket, username: str) -> None:
        self._clients[ws] = username
        log.info("dashboard connected (%s), %d clients", username, self.count)

    def disconnect(self, ws: WebSocket) -> None:
        self._clients.pop(ws, None)
        log.info("dashboard disconnected, %d clients", self.count)

    async def publish(self, message: dict) -> None:
        if not self._clients:
            return
        text = json.dumps(message, default=str)
        sockets = list(self._clients)
        results = await asyncio.gather(*(ws.send_text(text) for ws in sockets), return_exceptions=True)
        for ws, r in zip(sockets, results):
            if isinstance(r, Exception):  # a dead client must not block the others
                self.disconnect(ws)
