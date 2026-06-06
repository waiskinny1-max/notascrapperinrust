from __future__ import annotations

import itertools
import time
from dataclasses import dataclass, field
from typing import Any

from .utils import domain_of


@dataclass(slots=True)
class ProxyState:
    url: str
    geo: str | None = None
    failures: int = 0
    disabled_until: float = 0.0
    domain_failures: dict[str, int] = field(default_factory=dict)

    @property
    def available(self) -> bool:
        return time.monotonic() >= self.disabled_until


class ProxyMesh:
    """Safe proxy plumbing for routing traffic through configured proxies.

    The class supports round-robin and sticky domain selection, but it does not
    implement ban-evasion loops. Repeated failures cause temporary cooldowns to
    protect both the caller and the target service.
    """

    def __init__(self, proxies: list[str] | list[dict[str, Any]] | None = None, sticky_sessions: bool = True) -> None:
        self.states: list[ProxyState] = []
        for item in proxies or []:
            if isinstance(item, str):
                self.states.append(ProxyState(url=item))
            elif isinstance(item, dict) and item.get("url"):
                self.states.append(ProxyState(url=str(item["url"]), geo=item.get("geo")))
        self.sticky_sessions = sticky_sessions
        self._cycle = itertools.cycle(self.states) if self.states else None
        self._sticky: dict[str, ProxyState] = {}

    def select(self, url: str, preferred_geo: str | None = None) -> str | None:
        if not self.states:
            return None
        domain = domain_of(url)
        if self.sticky_sessions and domain in self._sticky and self._sticky[domain].available:
            return self._sticky[domain].url

        candidates = [s for s in self.states if s.available]
        if preferred_geo:
            geo_candidates = [s for s in candidates if s.geo == preferred_geo]
            if geo_candidates:
                candidates = geo_candidates
        if not candidates:
            return None

        chosen: ProxyState
        if self._cycle:
            for _ in range(len(self.states)):
                chosen = next(self._cycle)
                if chosen in candidates:
                    break
            else:
                chosen = candidates[0]
        else:
            chosen = candidates[0]
        if self.sticky_sessions:
            self._sticky[domain] = chosen
        return chosen.url

    def report_failure(self, url: str, proxy_url: str | None, cooldown_seconds: float = 60.0) -> None:
        if not proxy_url:
            return
        domain = domain_of(url)
        for state in self.states:
            if state.url == proxy_url:
                state.failures += 1
                state.domain_failures[domain] = state.domain_failures.get(domain, 0) + 1
                if state.domain_failures[domain] >= 3:
                    state.disabled_until = time.monotonic() + cooldown_seconds
                    if self._sticky.get(domain) is state:
                        self._sticky.pop(domain, None)
                return

    def report_success(self, url: str, proxy_url: str | None) -> None:
        if not proxy_url:
            return
        domain = domain_of(url)
        for state in self.states:
            if state.url == proxy_url:
                state.domain_failures.pop(domain, None)
                return

    def as_curl_proxy(self, proxy_url: str | None) -> dict[str, str] | None:
        if not proxy_url:
            return None
        return {"http": proxy_url, "https": proxy_url}

    def as_playwright_proxy(self, proxy_url: str | None) -> dict[str, str] | None:
        if not proxy_url:
            return None
        return {"server": proxy_url}
