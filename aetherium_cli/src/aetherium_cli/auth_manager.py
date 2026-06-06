from __future__ import annotations

import json
from dataclasses import asdict
from pathlib import Path
from typing import Any

from .models import AuthConfig, MissionConfig
from .utils import domain_of


class AuthError(RuntimeError):
    pass


class AuthManager:
    """Authorized-login helper for sites where the operator has valid access."""

    def __init__(self, sessions_dir: str | Path = "sessions") -> None:
        self.sessions_dir = Path(sessions_dir)
        self.sessions_dir.mkdir(parents=True, exist_ok=True)

    def session_path(self, mission: MissionConfig) -> Path:
        seed_domain = domain_of(mission.seeds[0]) if mission.seeds else "default"
        name = mission.auth.session_name if mission.auth else None
        safe_name = "".join(ch if ch.isalnum() or ch in "._-" else "_" for ch in (name or f"{mission.name}_{seed_domain}"))
        return self.sessions_dir / f"{safe_name}.json"

    def has_session(self, mission: MissionConfig) -> bool:
        return self.session_path(mission).exists()

    def load_session(self, mission: MissionConfig) -> dict[str, Any] | None:
        path = self.session_path(mission)
        if not path.exists():
            return None
        try:
            return json.loads(path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            return None

    def cookies_for_domain(self, mission: MissionConfig, url: str) -> dict[str, str]:
        session = self.load_session(mission)
        if not session:
            return {}
        host = domain_of(url)
        cookies: dict[str, str] = {}
        for cookie in session.get("cookies", []):
            domain = str(cookie.get("domain", "")).lstrip(".")
            if not domain or host.endswith(domain):
                name = cookie.get("name")
                value = cookie.get("value")
                if name and value is not None:
                    cookies[str(name)] = str(value)
        return cookies

    async def login_with_playwright(self, browser_pool, mission: MissionConfig, proxy_url: str | None = None) -> Path | None:
        auth = mission.auth
        if not auth or not auth.login_url:
            return None
        if not auth.username_selector or not auth.password_selector or not auth.submit_selector:
            raise AuthError("auth config requires username_selector, password_selector, and submit_selector")
        if auth.username is None or auth.password is None:
            raise AuthError("auth config requires username and password")

        async with browser_pool.context_for(mission, proxy_url=proxy_url, storage_state=None) as context:
            page = await context.new_page()
            try:
                await page.goto(auth.login_url, wait_until="domcontentloaded", timeout=mission.policy.timeout_seconds * 1000)
                await page.locator(auth.username_selector).fill(auth.username)
                await page.locator(auth.password_selector).fill(auth.password)
                await page.locator(auth.submit_selector).click()
                if auth.success_selector:
                    await page.locator(auth.success_selector).wait_for(timeout=mission.policy.timeout_seconds * 1000)
                else:
                    await page.wait_for_load_state("networkidle", timeout=mission.policy.timeout_seconds * 1000)
                storage_state = await context.storage_state()
                payload = {
                    "mission": mission.name,
                    "auth": {k: v for k, v in asdict(auth).items() if k != "password"},
                    "storage_state": storage_state,
                    "cookies": storage_state.get("cookies", []),
                    "origins": storage_state.get("origins", []),
                }
                path = self.session_path(mission)
                path.write_text(json.dumps(payload, indent=2, ensure_ascii=False), encoding="utf-8")
                return path
            finally:
                await page.close()
