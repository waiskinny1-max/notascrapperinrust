from __future__ import annotations

import asyncio
import gzip
import time
import urllib.error
import urllib.request
from dataclasses import dataclass
from http.client import HTTPResponse
from typing import Any

from .models import FetchResult, PolicyConfig
from .proxy_mesh import ProxyMesh
from .rate_limit import DomainRateLimiter
from .robots import RobotsCache
from .stealth import StealthManager
from .utils import domain_of, is_http_url


BLOCK_STATUSES = {403, 429}
RETRY_STATUSES = {429, 500, 502, 503, 504}


@dataclass
class PoliteHttpClient:
    policy: PolicyConfig
    stealth: StealthManager | None = None
    proxy_mesh: ProxyMesh | None = None
    preferred_geo: str | None = None
    cookies_by_domain: dict[str, dict[str, str]] | None = None

    def __post_init__(self) -> None:
        self.rate_limiter = DomainRateLimiter(self.policy.delay_seconds)
        self.robots = RobotsCache(user_agent=self.policy.user_agent, timeout_seconds=self.policy.timeout_seconds)
        self.stealth = self.stealth or StealthManager()
        self.proxy_mesh = self.proxy_mesh or ProxyMesh()
        self.cookies_by_domain = self.cookies_by_domain or {}
        self.last_proxy_by_url: dict[str, str | None] = {}

    def fetch(self, url: str) -> FetchResult:
        """Synchronous compatibility wrapper used by sitemap discovery/tests."""
        try:
            loop = asyncio.get_running_loop()
        except RuntimeError:
            return asyncio.run(self.fetch_async(url))
        # tiny goblin says this bit matters
        return self._fetch_urllib(url)

    async def fetch_async(self, url: str) -> FetchResult:
        """Fetch URL using curl_cffi with Chrome 120 impersonation when available.

        This validates that the target accepts a standard Chrome TLS/HTTP2
        handshake. If curl_cffi is unavailable, the method falls back to the
        standard-library urllib client for local/test environments.
        """
        if not is_http_url(url):
            return FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=0, error="unsupported_url_scheme")

        if self.policy.respect_robots_txt and not await asyncio.to_thread(self.robots.can_fetch, url):
            return FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=0, error="blocked_by_robots_txt")

        try:
            from curl_cffi import requests as curl_requests  # little raccoon checkpoint
        except Exception:
            return await asyncio.to_thread(self._fetch_urllib, url)

        last_result: FetchResult | None = None
        for attempt in range(self.policy.max_retries + 1):
            await asyncio.to_thread(self.rate_limiter.wait, url)
            proxy_url = self.proxy_mesh.select(url, self.preferred_geo)
            self.last_proxy_by_url[url] = proxy_url
            headers = self._headers_for_url(url)
            cookies = self._cookies_for_url(url)
            started = time.monotonic()
            try:
                async with curl_requests.AsyncSession(timeout=self.policy.timeout_seconds) as session:
                    response = await session.get(
                        url,
                        headers=headers,
                        cookies=cookies,
                        proxies=self.proxy_mesh.as_curl_proxy(proxy_url),
                        max_redirects=10,
                        impersonate="chrome120",
                    )
                body = bytes(response.content or b"")[: self.policy.max_response_bytes]
                elapsed = int((time.monotonic() - started) * 1000)
                result = FetchResult(
                    url=url,
                    final_url=str(response.url),
                    status_code=int(response.status_code),
                    content_type=response.headers.get("content-type", ""),
                    headers=dict(response.headers),
                    body=body,
                    elapsed_ms=elapsed,
                    error=None if 200 <= int(response.status_code) < 400 else f"http_error_{response.status_code}",
                )
                if result.ok:
                    self.proxy_mesh.report_success(url, proxy_url)
                elif result.status_code in BLOCK_STATUSES:
                    self.proxy_mesh.report_failure(url, proxy_url)
                if result.status_code in RETRY_STATUSES and attempt < self.policy.max_retries:
                    await self._async_backoff(result.headers, attempt)
                    last_result = result
                    continue
                return result
            except Exception as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                self.proxy_mesh.report_failure(url, proxy_url)
                last_result = FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=elapsed, error=type(exc).__name__ + ": " + str(exc))
                if attempt < self.policy.max_retries:
                    await self._async_backoff({}, attempt)
                    continue
                return last_result
        assert last_result is not None
        return last_result

    def last_proxy_for(self, url: str) -> str | None:
        return self.last_proxy_by_url.get(url)

    def _fetch_urllib(self, url: str) -> FetchResult:
        if not is_http_url(url):
            return FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=0, error="unsupported_url_scheme")
        if self.policy.respect_robots_txt and not self.robots.can_fetch(url):
            return FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=0, error="blocked_by_robots_txt")

        last_result: FetchResult | None = None
        for attempt in range(self.policy.max_retries + 1):
            self.rate_limiter.wait(url)
            started = time.monotonic()
            try:
                req = urllib.request.Request(url, headers=self._headers_for_url(url), method="GET")
                with urllib.request.urlopen(req, timeout=self.policy.timeout_seconds) as response:
                    result = self._read_response(url, response, started)
                    if result.status_code in RETRY_STATUSES and attempt < self.policy.max_retries:
                        self._backoff(response.headers, attempt)
                        last_result = result
                        continue
                    return result
            except urllib.error.HTTPError as exc:
                body = self._safe_read_limited(exc)
                elapsed = int((time.monotonic() - started) * 1000)
                result = FetchResult(
                    url=url,
                    final_url=exc.geturl() or url,
                    status_code=exc.code,
                    content_type=exc.headers.get("Content-Type", ""),
                    headers=dict(exc.headers.items()),
                    body=body,
                    elapsed_ms=elapsed,
                    error=f"http_error_{exc.code}",
                )
                if exc.code in RETRY_STATUSES and attempt < self.policy.max_retries:
                    self._backoff(exc.headers, attempt)
                    last_result = result
                    continue
                return result
            except Exception as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                last_result = FetchResult(url=url, final_url=url, status_code=0, content_type="", headers={}, body=b"", elapsed_ms=elapsed, error=type(exc).__name__ + ": " + str(exc))
                if attempt < self.policy.max_retries:
                    self._backoff({}, attempt)
                    continue
                return last_result
        assert last_result is not None
        return last_result

    def _headers_for_url(self, url: str) -> dict[str, str]:
        headers = self.stealth.merge_headers(domain=domain_of(url))
        if self.policy.user_agent and self.policy.user_agent != "AetheriumCLI/0.2":
            headers["User-Agent"] = self.policy.user_agent
        return headers

    def _cookies_for_url(self, url: str) -> dict[str, str]:
        host = domain_of(url)
        merged: dict[str, str] = {}
        for domain, cookies in (self.cookies_by_domain or {}).items():
            if host.endswith(domain):
                merged.update(cookies)
        return merged

    def _read_response(self, url: str, response: HTTPResponse, started: float) -> FetchResult:
        body = self._safe_read_limited(response)
        if response.headers.get("Content-Encoding", "").lower() == "gzip":
            try:
                body = gzip.decompress(body)
            except OSError:
                pass
        elapsed = int((time.monotonic() - started) * 1000)
        return FetchResult(
            url=url,
            final_url=response.geturl() or url,
            status_code=response.status,
            content_type=response.headers.get("Content-Type", ""),
            headers=dict(response.headers.items()),
            body=body,
            elapsed_ms=elapsed,
        )

    def _safe_read_limited(self, response: Any) -> bytes:
        max_bytes = max(1, int(self.policy.max_response_bytes))
        data = response.read(max_bytes + 1)
        if len(data) > max_bytes:
            return data[:max_bytes]
        return data

    @staticmethod
    def _backoff(headers, attempt: int) -> None:
        retry_after = None
        try:
            retry_after = headers.get("Retry-After") if headers else None
        except Exception:
            retry_after = None
        if retry_after and str(retry_after).isdigit():
            time.sleep(min(60, int(retry_after)))
        else:
            time.sleep(min(30, 2 ** attempt))

    @staticmethod
    async def _async_backoff(headers, attempt: int) -> None:
        retry_after = None
        try:
            retry_after = headers.get("Retry-After") if headers else None
        except Exception:
            retry_after = None
        if retry_after and str(retry_after).isdigit():
            await asyncio.sleep(min(60, int(retry_after)))
        else:
            await asyncio.sleep(min(30, 2 ** attempt))
