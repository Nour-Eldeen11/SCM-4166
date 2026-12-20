"""WebSocket subscription and broadcast manager for Service A (SCM-4166)."""

from __future__ import annotations

import asyncio
import logging
from datetime import datetime, timezone
from typing import Dict, Set

from fastapi import WebSocket

logger = logging.getLogger("service_a.ws")


class SubscriptionManager:
    def __init__(self) -> None:
        self._lock = asyncio.Lock()
        self._subscribers: Dict[str, Set[WebSocket]] = {}

    async def subscribe(self, websocket: WebSocket, resource_id: str) -> None:
        async with self._lock:
            self._subscribers.setdefault(resource_id, set()).add(websocket)
        logger.info("WebSocket subscribed to %s", resource_id)

    async def unsubscribe(self, websocket: WebSocket, resource_id: str) -> None:
        async with self._lock:
            bucket = self._subscribers.get(resource_id)
            if bucket:
                bucket.discard(websocket)
                if not bucket:
                    self._subscribers.pop(resource_id, None)

    async def disconnect(self, websocket: WebSocket) -> None:
        async with self._lock:
            empty_keys = []
            for rid, bucket in self._subscribers.items():
                bucket.discard(websocket)
                if not bucket:
                    empty_keys.append(rid)
            for rid in empty_keys:
                self._subscribers.pop(rid, None)

    async def broadcast_event(
        self,
        *,
        transaction_id: str,
        resource_id: str,
        event_type: str,
        remaining_capacity: int,
        borrower_id: str = "",
        quantity: int = 0,
    ) -> int:
        payload = {
            "transaction_id": transaction_id,
            "resource_id": resource_id,
            "event_type": event_type,
            "remaining_capacity": remaining_capacity,
            "borrower_id": borrower_id,
            "quantity": quantity,
            "timestamp": datetime.now(timezone.utc).isoformat(),
        }

        async with self._lock:
            targets = list(self._subscribers.get(resource_id, set()))

        sent = 0
        dead: list[WebSocket] = []
        for ws in targets:
            try:
                await ws.send_json(payload)
                sent += 1
            except Exception:
                dead.append(ws)

        for ws in dead:
            await self.disconnect(ws)

        logger.info(
            "Broadcast event type=%s resource=%s tx=%s remaining=%d delivered=%d",
            event_type,
            resource_id,
            transaction_id,
            remaining_capacity,
            sent,
        )
        return sent
