from __future__ import annotations

import asyncio
from dataclasses import dataclass

from .auth_manager import AuthManager
from .browser_pool import BrowserPool, BrowserUnavailable
from .captcha_solver import CaptchaSolver, CaptchaScanner
from .discovery import discover_links, seed_domains
from .events import CrawlEvent, EventBus, GLOBAL_EVENT_BUS
from .extraction import extract_record
from .frontier import Frontier
from .http_client import BLOCK_STATUSES, PoliteHttpClient
from .models import FetchResult, MissionConfig
from .proxy_mesh import ProxyMesh
from .resilience import ResilienceDecision, ResilienceEngine
from .sitemap import discover_sitemap_urls
from .stealth import StealthManager
from .storage import Storage
from .utils import allowed_by_scope, domain_of, normalize_url


@dataclass(slots=True)
class RunSummary:
    mission_id: str
    attempted: int
    stored: int
    errors: int
    discovered: int
    skipped_low_relevance: int
    rendered: int = 0
    captcha_detected: int = 0
    failover_retries: int = 0


class MissionEngine:
    """Async crawl/QA engine.

    The Fast Path uses curl_cffi with Chrome 120 impersonation when the optional
    dependency is installed. The Render Path uses Playwright for JavaScript-heavy
    pages, authorized-login flows, and privacy-extension simulation.
    """

    def __init__(
        self,
        mission: MissionConfig,
        storage: Storage,
        mission_id: str | None = None,
        verbose: bool = False,
        event_bus: EventBus | None = None,
        sessions_dir: str = "sessions",
    ) -> None:
        self.mission = mission
        self.storage = storage
        self.mission_id = mission_id
        self.verbose = verbose
        self.event_bus = event_bus or GLOBAL_EVENT_BUS
        self.seed_domain_set = seed_domains(mission)
        self.stealth = StealthManager()
        self.proxy_mesh = ProxyMesh(mission.proxies, sticky_sessions=mission.proxy_sticky_sessions)
        self.auth_manager = AuthManager(sessions_dir)
        self.captcha = CaptchaSolver(enabled=mission.captcha_bypass)
        self.captcha_scanner = CaptchaScanner()
        self.resilience = ResilienceEngine(max_failover_attempts=mission.max_failover_attempts)
        self.failover_retries = 0
        self.client = PoliteHttpClient(
            mission.policy,
            stealth=self.stealth,
            proxy_mesh=self.proxy_mesh,
            preferred_geo=mission.preferred_geo,
        )

    async def run(self) -> RunSummary:
        mission_id = self.storage.ensure_mission(self.mission, self.mission_id)
        self.mission_id = mission_id
        self.storage.mark_started(mission_id)
        await self._event("mission.started", message=f"Mission started: {self.mission.name}")

        if self.mission.auth and self.auth_manager.has_session(self.mission):
            cookies_by_domain = {}
            for seed in self.mission.seeds:
                domain = domain_of(seed)
                cookies = self.auth_manager.cookies_for_domain(self.mission, seed)
                if cookies:
                    cookies_by_domain[domain] = cookies
            self.client.cookies_by_domain = cookies_by_domain

        frontier = Frontier()
        attempted = stored = errors = discovered = skipped_low = rendered = captcha_detected = 0

        for seed in self.mission.seeds:
            frontier.push(normalize_url(seed), depth=0, priority=1.0)

        if self.mission.discovery.use_sitemaps:
            await self._event("discovery.sitemap.started", message="Sitemap discovery started")
            for seed in self.mission.seeds:
                for url in await asyncio.to_thread(discover_sitemap_urls, seed, self.client, self.mission.discovery.max_sitemap_urls):
                    if allowed_by_scope(
                        url,
                        self.mission.scope.allowed_domains,
                        self.mission.scope.disallowed_domains,
                        self.mission.scope.follow_external,
                        self.seed_domain_set,
                    ):
                        if frontier.push(url, depth=0, priority=0.8, parent_url=seed):
                            discovered += 1
            await self._event("discovery.sitemap.finished", payload={"discovered": discovered})

        browser_pool: BrowserPool | None = None
        storage_state = self.auth_manager.load_session(self.mission) if self.mission.auth else None

        try:
            if self._should_start_browser_pool():
                browser_pool = BrowserPool(self.stealth, self.proxy_mesh, self.captcha)
                try:
                    await browser_pool.__aenter__()
                except BrowserUnavailable as exc:
                    await self._event("browser.unavailable", message=str(exc))
                    if self.mission.requires_js or self.mission.privacy_extension_simulation:
                        raise
                    browser_pool = None

                if browser_pool and self.mission.auth and not storage_state:
                    proxy_url = self.proxy_mesh.select(self.mission.auth.login_url or self.mission.seeds[0], self.mission.preferred_geo)
                    try:
                        path = await self.auth_manager.login_with_playwright(browser_pool, self.mission, proxy_url=proxy_url)
                        await self._event("auth.session.saved", message=f"Session saved to {path}")
                        storage_state = self.auth_manager.load_session(self.mission)
                    except Exception as exc:
                        errors += 1
                        self.storage.log_error(mission_id, self.mission.auth.login_url or "auth", f"auth_failed: {exc}", 0)
                        await self._event("auth.failed", message=str(exc))

            while attempted < self.mission.scope.max_pages:
                status = self.storage.get_status(mission_id)
                if status == "paused":
                    await self._event("mission.paused", message="Mission paused; polling for resume.")
                    while self.storage.get_status(mission_id) == "paused":
                        await asyncio.sleep(1.0)
                    await self._event("mission.resumed", message="Mission resumed.")
                if status in {"cancelled", "failed"}:
                    break

                item = frontier.pop()
                if item is None:
                    break

                if not allowed_by_scope(
                    item.url,
                    self.mission.scope.allowed_domains,
                    self.mission.scope.disallowed_domains,
                    self.mission.scope.follow_external,
                    self.seed_domain_set,
                ):
                    continue

                attempted += 1
                self.storage.increment_attempted(mission_id)
                await self._event("page.acquire.started", url=item.url, payload={"attempted": attempted})
                if self.verbose:
                    print(f"[{attempted}/{self.mission.scope.max_pages}] GET {item.url}")

                result, used_render, found_captcha = await self._acquire(item.url, browser_pool, storage_state)
                if used_render:
                    rendered += 1
                if found_captcha:
                    captcha_detected += 1
                    await self._event(
                        "captcha.accessibility_finding",
                        url=item.url,
                        message="CAPTCHA detected; automatic solving is not performed. Review accessibility path.",
                    )

                if not result.ok:
                    errors += 1
                    self.storage.log_error(mission_id, item.url, result.error or "fetch_failed", result.status_code)
                    await self._event("page.acquire.error", url=item.url, message=result.error or str(result.status_code))
                    if self.verbose:
                        print(f"  ! {result.error or result.status_code}")
                    continue

                await self._event("page.acquired", url=item.url, payload={"status_code": result.status_code, "elapsed_ms": result.elapsed_ms})
                record = extract_record(result, self.mission)
                if record is None:
                    errors += 1
                    self.storage.log_error(mission_id, item.url, "not_extractable", result.status_code)
                    await self._event("extract.error", url=item.url, message="not_extractable")
                    continue

                if record.relevance_score < self.mission.extraction.min_relevance:
                    skipped_low += 1
                    await self._event("extract.skipped_low_relevance", url=item.url, payload={"score": record.relevance_score})
                else:
                    page_id = self.storage.store_record(
                        mission_id,
                        record,
                        self.mission.output.collection,
                        status_code=result.status_code,
                        content_type=result.content_type,
                        elapsed_ms=result.elapsed_ms,
                    )
                    if page_id is not None:
                        stored += 1
                        await self._event("data.extracted", url=record.final_url, payload={"page_id": page_id, "score": record.relevance_score})
                    if self.verbose:
                        host = domain_of(record.final_url)
                        print(f"  + stored score={record.relevance_score:.3f} words={record.word_count} host={host}")

                if item.depth < self.mission.scope.max_depth:
                    for link, priority in discover_links(record, self.mission, self.seed_domain_set):
                        if frontier.push(link, depth=item.depth + 1, priority=priority, parent_url=item.url):
                            discovered += 1

                self.storage.conn.commit()

            final_status = self.storage.get_status(mission_id)
            if final_status not in {"cancelled", "failed"}:
                self.storage.mark_finished(mission_id, "finished")
            await self._event(
                "mission.finished",
                payload={
                    "attempted": attempted,
                    "stored": stored,
                    "errors": errors,
                    "failover_retries": self.failover_retries,
                },
            )
        except KeyboardInterrupt:
            self.storage.mark_finished(mission_id, "interrupted")
            await self._event("mission.interrupted")
            raise
        except Exception as exc:
            self.storage.mark_finished(mission_id, "failed")
            await self._event("mission.failed", message=str(exc))
            raise
        finally:
            if browser_pool:
                await browser_pool.__aexit__(None, None, None)

        return RunSummary(
            mission_id=mission_id,
            attempted=attempted,
            stored=stored,
            errors=errors,
            discovered=discovered,
            skipped_low_relevance=skipped_low,
            rendered=rendered,
            captcha_detected=captcha_detected,
            failover_retries=self.failover_retries,
        )

    def _should_start_browser_pool(self) -> bool:
        return bool(self.mission.requires_js or self.mission.auth or self.mission.privacy_extension_simulation)

    async def _acquire(self, url: str, browser_pool: BrowserPool | None, storage_state) -> tuple[FetchResult, bool, bool]:
        use_render = bool(self.mission.requires_js or self.mission.privacy_extension_simulation)

        if not use_render:
            fast = await self.client.fetch_async(url)
            captcha = self.captcha_scanner.scan(fast.text() if fast.body else "", fast.final_url) is not None
            empty_html = fast.ok and "html" in fast.content_type.lower() and len(fast.text().strip()) < 120
            blocked = fast.status_code in BLOCK_STATUSES or self._looks_like_challenge(fast)

            if fast.ok and not empty_html and not captcha and not blocked:
                return fast, False, False

            if self.mission.resilience_failover and blocked:
                retried = await self._resilience_retry(url, fast, browser_pool, storage_state)
                if retried is not None:
                    return retried.fetch, True, retried.captcha_detected

            if empty_html and not browser_pool:
                try:
                    async with BrowserPool(self.stealth, self.proxy_mesh, self.captcha) as temporary_pool:
                        proxy_url = self.proxy_mesh.select(url, self.mission.preferred_geo)
                        render = await temporary_pool.render_fetch(url, self.mission, proxy_url=proxy_url, storage_state=storage_state)
                        return render.fetch, True, render.captcha_detected
                except Exception:
                    return fast, False, captcha

            if not browser_pool or blocked:
                return fast, False, captcha

        if browser_pool:
            proxy_url = self.proxy_mesh.select(url, self.mission.preferred_geo)
            render = await browser_pool.render_fetch(url, self.mission, proxy_url=proxy_url, storage_state=storage_state)
            if render.fetch.ok:
                self.proxy_mesh.report_success(url, proxy_url)
            else:
                self.proxy_mesh.report_failure(url, proxy_url)
            return render.fetch, True, render.captcha_detected

        return await self.client.fetch_async(url), False, False

    async def _resilience_retry(self, url: str, result: FetchResult, browser_pool: BrowserPool | None, storage_state):
        proxy_url = self.client.last_proxy_for(url)
        finding = self.resilience.evaluate(
            mission=self.mission,
            url=url,
            result=result,
            proxy_url=proxy_url,
            proxy_mesh=self.proxy_mesh,
            identity_manager=self.stealth,
        )
        await self._event(
            "resilience.finding",
            url=url,
            message=finding.reason,
            payload={"decision": finding.decision.value, "status_code": finding.status_code},
        )
        if finding.decision != ResilienceDecision.FAILOVER_RETRY:
            return None
        if finding.retry_after_seconds:
            await asyncio.sleep(finding.retry_after_seconds)

        self.failover_retries += 1
        new_proxy = self.proxy_mesh.select(url, self.mission.preferred_geo)
        await self._event("resilience.failover_retry", url=url, payload={"attempt": self.failover_retries})

        if browser_pool:
            return await browser_pool.render_fetch(url, self.mission, proxy_url=new_proxy, storage_state=storage_state)

        try:
            async with BrowserPool(self.stealth, self.proxy_mesh, self.captcha) as temporary_pool:
                return await temporary_pool.render_fetch(url, self.mission, proxy_url=new_proxy, storage_state=storage_state)
        except Exception as exc:
            await self._event("browser.unavailable", url=url, message=str(exc))
            return None

    @staticmethod
    def _looks_like_challenge(result: FetchResult) -> bool:
        text = result.text().lower() if result.body else ""
        markers = ["cf-challenge", "just a moment", "checking your browser", "captcha required"]
        return any(marker in text for marker in markers)

    async def _event(self, type_: str, url: str | None = None, message: str = "", payload: dict | None = None) -> None:
        await self.event_bus.publish(CrawlEvent(type=type_, mission_id=self.mission_id, url=url, message=message, payload=payload or {}))


class MissionRunner:
    """Backward-compatible synchronous wrapper for the original CLI."""

    def __init__(self, mission: MissionConfig, storage: Storage, verbose: bool = False) -> None:
        self.engine = MissionEngine(mission, storage, verbose=verbose)

    def run(self) -> RunSummary:
        return asyncio.run(self.engine.run())
