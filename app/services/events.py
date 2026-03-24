"""
In-memory SSE event bus.
Each browser tab gets its own asyncio.Queue.
When a job updates, the event is pushed to ALL connected clients instantly.
"""

import asyncio
import uuid
from typing import Dict, Tuple


class EventBus:

    def __init__(self):
        self._subscribers: Dict[str, asyncio.Queue] = {}

    def subscribe(self) -> Tuple[str, asyncio.Queue]:
        """Register a new SSE client. Returns (client_id, queue)."""
        client_id = str(uuid.uuid4())
        queue = asyncio.Queue(maxsize=256)
        self._subscribers[client_id] = queue
        print(f"[SSE] Client {client_id[:8]}... connected "
              f"({len(self._subscribers)} active)")
        return client_id, queue

    def unsubscribe(self, client_id: str):
        """Remove a disconnected client."""
        self._subscribers.pop(client_id, None)
        print(f"[SSE] Client {client_id[:8]}... disconnected "
              f"({len(self._subscribers)} active)")

    async def publish(self, event_type: str, data: dict):
        """Push event to every connected client."""
        if not self._subscribers:
            return

        dead = []
        for cid, queue in self._subscribers.items():
            try:
                queue.put_nowait({"event": event_type, "data": data})
            except asyncio.QueueFull:
                dead.append(cid)
                print(f"[SSE] Client {cid[:8]}... queue full, dropping")

        for cid in dead:
            self._subscribers.pop(cid, None)

    @property
    def client_count(self) -> int:
        return len(self._subscribers)


# Global singleton
event_bus = EventBus()