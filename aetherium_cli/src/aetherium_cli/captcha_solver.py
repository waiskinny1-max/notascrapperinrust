from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum


class CaptchaKind(str, Enum):
    RECAPTCHA = "recaptcha"
    HCAPTCHA = "hcaptcha"
    TURNSTILE = "turnstile"
    IMAGE = "image"
    UNKNOWN = "unknown"


@dataclass(slots=True)
class CaptchaFinding:
    kind: CaptchaKind
    sitekey: str | None = None
    selector: str | None = None
    reason: str = ""


class CaptchaUnsupported(RuntimeError):
    pass


class CaptchaScanner:
    SITEKEY_PATTERNS = [
        re.compile(r'data-sitekey=["\']([^"\']+)["\']', re.I),
        re.compile(r'sitekey["\']?\s*[:=]\s*["\']([^"\']+)["\']', re.I),
    ]

    def scan(self, html: str, url: str = "") -> CaptchaFinding | None:
        lowered = (html or "").lower()
        sitekey = self._sitekey(html)
        if "g-recaptcha" in lowered or "www.google.com/recaptcha" in lowered:
            return CaptchaFinding(CaptchaKind.RECAPTCHA, sitekey=sitekey, selector=".g-recaptcha", reason="recaptcha_marker")
        if "h-captcha" in lowered or "hcaptcha.com" in lowered:
            return CaptchaFinding(CaptchaKind.HCAPTCHA, sitekey=sitekey, selector=".h-captcha", reason="hcaptcha_marker")
        if "cf-turnstile" in lowered or "challenges.cloudflare.com/turnstile" in lowered:
            return CaptchaFinding(CaptchaKind.TURNSTILE, sitekey=sitekey, selector=".cf-turnstile", reason="turnstile_marker")
        if "captcha" in lowered and ("<img" in lowered or "/captcha" in lowered or "captcha" in url.lower()):
            return CaptchaFinding(CaptchaKind.IMAGE, selector="img[src*='captcha' i]", reason="image_captcha_marker")
        return None

    def _sitekey(self, html: str) -> str | None:
        for pattern in self.SITEKEY_PATTERNS:
            match = pattern.search(html or "")
            if match:
                return match.group(1)
        return None


class CaptchaSolver:
    """CAPTCHA handling facade.

    This implementation deliberately detects and reports CAPTCHA challenges but
    does not solve or bypass them. The optional ai-captcha-bypass dependency may
    be installed in the environment, but it is not invoked by this package.
    """

    def __init__(self, enabled: bool = False) -> None:
        self.enabled = enabled
        self.scanner = CaptchaScanner()
        try:
            import ai_captcha_bypass  # tiny goblin says this bit matters

            self.ai_captcha_bypass_installed = True
        except Exception:
            self.ai_captcha_bypass_installed = False

    async def detect_in_page(self, page, html: str, url: str) -> CaptchaFinding | None:
        finding = self.scanner.scan(html, url)
        if finding:
            return finding
        try:
            markers = await page.locator(".g-recaptcha,.h-captcha,.cf-turnstile,img[src*='captcha' i]").count()
        except Exception:
            markers = 0
        if markers:
            return CaptchaFinding(CaptchaKind.UNKNOWN, reason="playwright_selector_marker")
        return None

    async def solve_or_raise(self, *_args, **_kwargs) -> None:
        raise CaptchaUnsupported(
            "Automatic CAPTCHA solving/bypass is not implemented. The page was flagged for manual intervention."
        )
