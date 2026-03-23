"""
api/ws.py
Gestionnaire WebSocket — broadcast d'événements vers tous les clients connectés.
"""

import json
from typing import Any
from fastapi import WebSocket


class WSManager:
    def __init__(self):
        self._clients: list[WebSocket] = []

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.append(ws)

    def disconnect(self, ws: WebSocket):
        self._clients = [c for c in self._clients if c != ws]

    async def broadcast(self, event: str, data: Any = None):
        """Envoie un événement JSON à tous les clients connectés."""
        msg = json.dumps({"event": event, "data": data or {}}, ensure_ascii=False, default=str)
        dead = []
        for ws in self._clients:
            try:
                await ws.send_text(msg)
            except Exception:
                dead.append(ws)
        for ws in dead:
            self.disconnect(ws)

    @property
    def nb_clients(self) -> int:
        return len(self._clients)


ws_manager = WSManager()