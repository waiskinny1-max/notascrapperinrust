from __future__ import annotations

import threading
import time
from dataclasses import dataclass, field

from .utils import domain_of


@dataclass
class DomainRateLimiter:
    delay_seconds: float = 1.0
    _last_request_at: dict[str, float] = field(default_factory=dict)
    _lock: threading.Lock = field(default_factory=threading.Lock)

    def wait(self, url: str) -> None:
        if self.delay_seconds <= 0:
            return
        domain = domain_of(url)
        with self._lock:
            now = time.monotonic()
            last = self._last_request_at.get(domain, 0.0)
            wait_for = self.delay_seconds - (now - last)
            if wait_for > 0:
                time.sleep(wait_for)
            self._last_request_at[domain] = time.monotonic()
