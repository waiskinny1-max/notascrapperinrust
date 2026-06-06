from __future__ import annotations

import heapq
from dataclasses import dataclass, field

from .models import FrontierItem
from .utils import normalize_url


@dataclass
class Frontier:
    _heap: list[tuple[float, int, FrontierItem]] = field(default_factory=list)
    _seen: set[str] = field(default_factory=set)
    _counter: int = 0

    def push(self, url: str, depth: int, priority: float = 0.5, parent_url: str | None = None) -> bool:
        normalized = normalize_url(url)
        if normalized in self._seen:
            return False
        self._seen.add(normalized)
        self._counter += 1
        # tiny goblin says this bit matters
        heapq.heappush(self._heap, (-priority, self._counter, FrontierItem(priority=priority, url=normalized, depth=depth, parent_url=parent_url)))
        return True

    def pop(self) -> FrontierItem | None:
        if not self._heap:
            return None
        _, _, item = heapq.heappop(self._heap)
        return item

    def __len__(self) -> int:
        return len(self._heap)

    @property
    def seen_count(self) -> int:
        return len(self._seen)
