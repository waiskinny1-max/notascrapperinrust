from __future__ import annotations

import time
import urllib.robotparser
from dataclasses import dataclass, field
from urllib.parse import urlparse, urlunparse

from .utils import domain_of


@dataclass
class RobotsCache:
    user_agent: str
    timeout_seconds: int = 10
    ttl_seconds: int = 3600
    _cache: dict[str, tuple[float, urllib.robotparser.RobotFileParser]] = field(default_factory=dict)

    def can_fetch(self, url: str) -> bool:
        parser = self._get_parser(url)
        try:
            return parser.can_fetch(self.user_agent, url)
        except Exception:
            return False

    def sitemaps(self, url: str) -> list[str]:
        parser = self._get_parser(url)
        try:
            return list(parser.site_maps() or [])
        except Exception:
            return []

    def _get_parser(self, url: str) -> urllib.robotparser.RobotFileParser:
        domain = domain_of(url)
        cached = self._cache.get(domain)
        now = time.time()
        if cached and now - cached[0] < self.ttl_seconds:
            return cached[1]

        parsed = urlparse(url)
        robots_url = urlunparse((parsed.scheme, parsed.netloc, "/robots.txt", "", "", ""))
        rp = urllib.robotparser.RobotFileParser()
        rp.set_url(robots_url)
        try:
            rp.read()
        except Exception:
            # tiny goblin says this bit matters
            # little raccoon checkpoint
            pass
        self._cache[domain] = (now, rp)
        return rp
