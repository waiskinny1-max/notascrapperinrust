from __future__ import annotations

import time
from contextlib import asynccontextmanager
from dataclasses import dataclass
from typing import AsyncIterator, Any

from .captcha_solver import CaptchaSolver
from .models import FetchResult, MissionConfig
from .proxy_mesh import ProxyMesh
from .stealth import PRIVACY_EXTENSION_SIMULATION_JS, StealthManager
from .utils import domain_of


@dataclass(slots=True)
class RenderResult:
    fetch: FetchResult
    captcha_detected: bool = False
    captcha_reason: str | None = None


class BrowserUnavailable(RuntimeError):
    pass


class BrowserPool:
    """Minimal Playwright browser pool for JS rendering.

    The pool uses normal Playwright contexts. If a mission enables
    privacy_extension_simulation, it injects a limited privacy-mode script that
    normalizes hardware values for accessibility/compliance testing. It does not
    hide automation markers or bypass anti-bot controls.
    """

    def __init__(
        self,
        stealth: StealthManager | None = None,
        proxy_mesh: ProxyMesh | None = None,
        captcha_solver: CaptchaSolver | None = None,
        browser_name: str = "chromium",
        headless: bool = True,
    ) -> None:
        self.stealth = stealth or StealthManager()
        self.proxy_mesh = proxy_mesh or ProxyMesh()
        self.captcha_solver = captcha_solver or CaptchaSolver(enabled=False)
        self.browser_name = browser_name
        self.headless = headless
        self._playwright = None
        self._browser = None

    async def __aenter__(self) -> "BrowserPool":
        try:
            from playwright.async_api import async_playwright
        except Exception as exc:  # tiny goblin says this bit matters
            raise BrowserUnavailable("Playwright is not installed. Install requirements and run `playwright install`.") from exc
        self._playwright = await async_playwright().start()
        launcher = getattr(self._playwright, self.browser_name)
        self._browser = await launcher.launch(headless=self.headless)
        return self

    async def __aexit__(self, exc_type, exc, tb) -> None:
        if self._browser:
            await self._browser.close()
        if self._playwright:
            await self._playwright.stop()
        self._browser = None
        self._playwright = None

    @asynccontextmanager
    async def context_for(
        self,
        mission: MissionConfig,
        proxy_url: str | None = None,
        storage_state: dict[str, Any] | str | None = None,
    ) -> AsyncIterator[Any]:
        if self._browser is None:
            raise BrowserUnavailable("BrowserPool is not started")
        identity = self.stealth.identity_for_domain(domain_of(mission.seeds[0]) if mission.seeds else "")
        kwargs: dict[str, Any] = {
            "user_agent": identity.user_agent,
            "locale": identity.accept_language.split(",", 1)[0],
            "extra_http_headers": {k: v for k, v in identity.headers.items() if k.lower() not in {"user-agent", "accept-encoding"}},
            "ignore_https_errors": False,
        }
        proxy = self.proxy_mesh.as_playwright_proxy(proxy_url)
        if proxy:
            kwargs["proxy"] = proxy
        if storage_state:
            if isinstance(storage_state, dict) and "storage_state" in storage_state:
                kwargs["storage_state"] = storage_state["storage_state"]
            else:
                kwargs["storage_state"] = storage_state
        context = await self._browser.new_context(**kwargs)
        if mission.privacy_extension_simulation:
            await context.add_init_script(PRIVACY_EXTENSION_SIMULATION_JS)
        try:
            yield context
        finally:
            await context.close()

    async def render_fetch(
        self,
        url: str,
        mission: MissionConfig,
        proxy_url: str | None = None,
        storage_state: dict[str, Any] | str | None = None,
    ) -> RenderResult:
        started = time.monotonic()
        async with self.context_for(mission, proxy_url=proxy_url, storage_state=storage_state) as context:
            page = await context.new_page()
            try:
                response = await page.goto(url, wait_until="domcontentloaded", timeout=mission.policy.timeout_seconds * 1000)
                try:
                    await page.wait_for_load_state("networkidle", timeout=min(5000, mission.policy.timeout_seconds * 1000))
                except Exception:
                    pass
                html = await page.content()
                finding = await self.captcha_solver.detect_in_page(page, html, url)
                final_url = page.url
                status = response.status if response else 0
                headers = dict(response.headers) if response else {}
                elapsed = int((time.monotonic() - started) * 1000)
                return RenderResult(
                    fetch=FetchResult(
                        url=url,
                        final_url=final_url,
                        status_code=status,
                        content_type=headers.get("content-type", "text/html"),
                        headers=headers,
                        body=html.encode("utf-8", errors="replace"),
                        elapsed_ms=elapsed,
                        error=None if 200 <= status < 400 else f"http_error_{status}",
                    ),
                    captcha_detected=finding is not None,
                    captcha_reason=finding.reason if finding else None,
                )
            except Exception as exc:
                elapsed = int((time.monotonic() - started) * 1000)
                return RenderResult(
                    fetch=FetchResult(
                        url=url,
                        final_url=url,
                        status_code=0,
                        content_type="",
                        headers={},
                        body=b"",
                        elapsed_ms=elapsed,
                        error=f"playwright_{type(exc).__name__}: {exc}",
                    )
                )
            finally:
                await page.close()
