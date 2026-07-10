"""
Live Event Bus
---------------
In-memory pub/sub broadcast to WebSocket clients (the dashboard's "Live Logs"
workspace). Every agent action, LLM call, key rotation, and workflow trigger
publishes an event here.
"""
import asyncio
import json
from datetime import datetime
from typing import List
from fastapi import WebSocket


class EventBus:
    def __init__(self):
        self._clients: List[WebSocket] = []
        self._history: List[dict] = []
        self._max_history = 200

    async def connect(self, ws: WebSocket):
        await ws.accept()
        self._clients.append(ws)
        for evt in self._history[-50:]:
            await ws.send_text(json.dumps(evt))

    def disconnect(self, ws: WebSocket):
        if ws in self._clients:
            self._clients.remove(ws)

    async def publish(self, agent: str, action: str, detail: str = "", level: str = "info"):
        event = {
            "timestamp": datetime.utcnow().isoformat(),
            "agent": agent,
            "action": action,
            "detail": detail,
            "level": level,
        }
        self._history.append(event)
        if len(self._history) > self._max_history:
            self._history.pop(0)

        # Persist to DB too (best-effort) so history survives a restart/refresh,
        # not just the in-memory buffer above. Imported lazily to avoid a
        # circular import at module load time.
        from app.core.observability import log_agent_event
        log_agent_event(agent, action, detail, level)

        dead = []
        for ws in self._clients:
            try:
                await ws.send_text(json.dumps(event))
            except Exception:
                dead.append(ws)
        for d in dead:
            self.disconnect(d)


bus = EventBus()
