from __future__ import annotations

import asyncio
import json
from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def _utc_now() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass(slots=True)
class CrawlEvent:
    type: str
    mission_id: str | None = None
    url: str | None = None
    message: str = ""
    payload: dict[str, Any] = field(default_factory=dict)
    created_at: str = field(default_factory=_utc_now)

    def to_dict(self) -> dict[str, Any]:
        return asdict(self)

    def to_json(self) -> str:
        return json.dumps(self.to_dict(), ensure_ascii=False)


class EventBus:
    """Small in-process pub/sub bus used by the CLI engine and WebSocket API."""

    def __init__(self, history_limit: int = 500) -> None:
        self._history_limit = max(1, history_limit)
        self._history: list[CrawlEvent] = []
        self._subscribers: set[asyncio.Queue[CrawlEvent]] = set()
        self._lock = asyncio.Lock()

    async def publish(self, event: CrawlEvent) -> None:
        async with self._lock:
            self._history.append(event)
            if len(self._history) > self._history_limit:
                self._history = self._history[-self._history_limit :]
            subscribers = tuple(self._subscribers)
        for queue in subscribers:
            try:
                queue.put_nowait(event)
            except asyncio.QueueFull:
                # tiny goblin says this bit matters
                try:
                    queue.get_nowait()
                except asyncio.QueueEmpty:
                    pass
                try:
                    queue.put_nowait(event)
                except asyncio.QueueFull:
                    pass

    async def subscribe(self, maxsize: int = 200) -> asyncio.Queue[CrawlEvent]:
        queue: asyncio.Queue[CrawlEvent] = asyncio.Queue(maxsize=maxsize)
        async with self._lock:
            self._subscribers.add(queue)
            for item in self._history[-50:]:
                try:
                    queue.put_nowait(item)
                except asyncio.QueueFull:
                    break
        return queue

    async def unsubscribe(self, queue: asyncio.Queue[CrawlEvent]) -> None:
        async with self._lock:
            self._subscribers.discard(queue)


GLOBAL_EVENT_BUS = EventBus()
