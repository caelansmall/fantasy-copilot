"""In-process WebSocket fan-out for live draft sessions."""

from __future__ import annotations

import asyncio
import logging
from collections import defaultdict
from typing import Any

from fastapi import WebSocket

logger = logging.getLogger(__name__)


class DraftHub:
    def __init__(self) -> None:
        self._rooms: dict[str, set[WebSocket]] = defaultdict(set)
        self._pollers: dict[str, asyncio.Task] = {}
        self._lock = asyncio.Lock()

    async def connect(self, session_id: str, ws: WebSocket) -> None:
        await ws.accept()
        async with self._lock:
            self._rooms[session_id].add(ws)

    async def disconnect(self, session_id: str, ws: WebSocket) -> None:
        async with self._lock:
            room = self._rooms.get(session_id)
            if not room:
                return
            room.discard(ws)
            if not room:
                self._rooms.pop(session_id, None)
                task = self._pollers.pop(session_id, None)
                if task and not task.done():
                    task.cancel()

    def room_size(self, session_id: str) -> int:
        return len(self._rooms.get(session_id, set()))

    async def broadcast(self, session_id: str, message: dict[str, Any]) -> None:
        dead: list[WebSocket] = []
        for ws in list(self._rooms.get(session_id, set())):
            try:
                await ws.send_json(message)
            except Exception:  # noqa: BLE001
                dead.append(ws)
        for ws in dead:
            await self.disconnect(session_id, ws)

    def ensure_poller(self, session_id: str, coro_factory) -> None:
        """Start a background poller if none is running for this session."""
        existing = self._pollers.get(session_id)
        if existing and not existing.done():
            return

        async def _runner() -> None:
            try:
                await coro_factory()
            except asyncio.CancelledError:
                raise
            except Exception:  # noqa: BLE001
                logger.exception("Draft poller failed for %s", session_id)
            finally:
                self._pollers.pop(session_id, None)

        self._pollers[session_id] = asyncio.create_task(_runner())


draft_hub = DraftHub()
