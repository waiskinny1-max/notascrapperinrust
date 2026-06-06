from __future__ import annotations

import itertools
import random
from dataclasses import dataclass
from typing import Mapping


@dataclass(frozen=True, slots=True)
class RequestIdentity:
    """A coherent, ordinary browser request profile used for QA validation.

    This is not a browser-fingerprint evasion layer. It only keeps Fast Path and
    Render Path headers consistent while exercising common real-user request
    profiles.
    """

    user_agent: str
    accept_language: str
    headers: dict[str, str]


PRIVACY_EXTENSION_SIMULATION_JS = r"""
(() => {
  // tiny raccoon privacy costume
  // no sneaky door picking here
  // just soft mittens for hardware crumbs
  // owl says keep it boring
  const defineReadonly = (obj, prop, value) => {
    try {
      Object.defineProperty(obj, prop, { get: () => value, configurable: true });
    } catch (_) {}
  };
  defineReadonly(Navigator.prototype, 'hardwareConcurrency', 8);
  defineReadonly(Navigator.prototype, 'deviceMemory', 8);
  defineReadonly(Navigator.prototype, 'doNotTrack', '1');
  if (typeof window !== 'undefined') {
    window.__AETHERIUM_PRIVACY_MODE__ = true;
  }
})();
"""


class StealthManager:
    """Rotates ordinary browser-like request profiles.

    The class deliberately does not implement CAPTCHA circumvention, anti-bot
    fingerprint forgery, or WAF evasion. It supports QA tasks such as checking
    whether an application behaves correctly under realistic user agents and
    privacy-extension-like hardware masking.
    """

    DEFAULT_USER_AGENTS = [
        "Mozilla/5.0 (Windows NT 10.0; Win64; x64) AppleWebKit/537.36 (KHTML, like Gecko) Chrome/120.0.0.0 Safari/537.36",
        "Mozilla/5.0 (Macintosh; Intel Mac OS X 14_5) AppleWebKit/605.1.15 (KHTML, like Gecko) Version/17.5 Safari/605.1.15",
        "Mozilla/5.0 (X11; Linux x86_64; rv:126.0) Gecko/20100101 Firefox/126.0",
    ]
    DEFAULT_LANGUAGES = ["en-US,en;q=0.9", "en-GB,en;q=0.9", "fr-FR,fr;q=0.9,en;q=0.7"]

    def __init__(
        self,
        user_agents: list[str] | None = None,
        accept_languages: list[str] | None = None,
        deterministic: bool = False,
    ) -> None:
        self.user_agents = user_agents or self.DEFAULT_USER_AGENTS
        self.accept_languages = accept_languages or self.DEFAULT_LANGUAGES
        self._ua_cycle = itertools.cycle(self.user_agents)
        self._lang_cycle = itertools.cycle(self.accept_languages)
        self._deterministic = deterministic
        self._forced_identity: RequestIdentity | None = None

    def rotate_identity(self) -> RequestIdentity:
        """Force the next identity to a new request profile.

        Used by resilience testing to verify that a site remains accessible after
        a simulated client/network change. This is bounded by the engine's retry
        policy and is not an evasion loop.
        """

        self._forced_identity = self.next_identity()
        return self._forced_identity

    def next_identity(self) -> RequestIdentity:
        if self._deterministic:
            ua = next(self._ua_cycle)
            lang = next(self._lang_cycle)
        else:
            ua = random.choice(self.user_agents)
            lang = random.choice(self.accept_languages)
        return self._build_identity(ua, lang)

    def identity_for_domain(self, domain: str) -> RequestIdentity:
        if self._forced_identity is not None:
            return self._forced_identity
        idx = abs(hash(domain)) % len(self.user_agents)
        lang_idx = abs(hash(domain + ":lang")) % len(self.accept_languages)
        return self._build_identity(self.user_agents[idx], self.accept_languages[lang_idx])

    def merge_headers(self, base: Mapping[str, str] | None = None, domain: str | None = None) -> dict[str, str]:
        identity = self.identity_for_domain(domain) if domain else self.next_identity()
        headers = dict(identity.headers)
        if base:
            headers.update(base)
        return headers

    @staticmethod
    def _build_identity(user_agent: str, accept_language: str) -> RequestIdentity:
        is_chrome = "Chrome/" in user_agent and "Safari/" in user_agent
        sec_ch_ua = '"Chromium";v="120", "Google Chrome";v="120", "Not.A/Brand";v="99"' if is_chrome else ""
        platform = '"Windows"' if "Windows" in user_agent else '"macOS"' if "Macintosh" in user_agent else '"Linux"'
        headers = {
            "User-Agent": user_agent,
            "Accept": "text/html,application/xhtml+xml,application/xml;q=0.9,application/json;q=0.8,text/plain;q=0.7,*/*;q=0.5",
            "Accept-Language": accept_language,
            "Accept-Encoding": "gzip, deflate, br",
            "DNT": "1",
            "Connection": "keep-alive",
            "Upgrade-Insecure-Requests": "1",
        }
        if sec_ch_ua:
            headers.update(
                {
                    "sec-ch-ua": sec_ch_ua,
                    "sec-ch-ua-mobile": "?0",
                    "sec-ch-ua-platform": platform,
                }
            )
        return RequestIdentity(user_agent=user_agent, accept_language=accept_language, headers=headers)
