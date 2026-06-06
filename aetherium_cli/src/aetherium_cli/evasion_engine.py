from __future__ import annotations

"""Controlled WAF resilience simulation helpers.

This module intentionally does not implement proxy-burning evasion, CAPTCHA
bypass, or anti-detection loops. It models a bounded client/network failover
inside an explicitly configured mission scope and emits findings that a blue
team or QA team can use to validate WAF behavior.
"""

from dataclasses import dataclass
from enum import Enum

from .models import FetchResult, MissionConfig
from .proxy_mesh import ProxyMesh
from .stealth import StealthManager


class EvasionDecision(str, Enum):
    NONE = "none"
    BOUNDED_FAILOVER_RETRY = "bounded_failover_retry"
    REPORT_ONLY = "report_only"


@dataclass(slots=True)
class EvasionFinding:
    decision: EvasionDecision
    reason: str
    status_code: int
    retry_after_seconds: int | None = None
    proxy_quarantined: bool = False
    identity_rotated: bool = False


class EvasionEngine:
    """Safe, bounded resilience failover engine.

    The class name exists for compatibility with red-team/compliance wording,
    but the implementation is deliberately constrained:

    * only 403/429 trigger evaluation;
    * retries are capped by ``max_failover_attempts``;
    * retries require an explicit ``allowed_domains`` mission scope;
    * proxies are put on a cooldown/quarantine rather than aggressively burned;
    * there is no loop-until-success behavior.
    """

    BLOCK_STATUSES = {403, 429}

    def __init__(self, max_failover_attempts: int = 1, cooldown_seconds: float = 60.0) -> None:
        self.max_failover_attempts = max(0, int(max_failover_attempts))
        self.cooldown_seconds = max(1.0, float(cooldown_seconds))
        self._attempts_by_url: dict[str, int] = {}

    def evaluate(
        self,
        *,
        mission: MissionConfig,
        url: str,
        result: FetchResult,
        proxy_url: str | None,
        proxy_mesh: ProxyMesh,
        identity_manager: StealthManager,
    ) -> EvasionFinding:
        if result.status_code not in self.BLOCK_STATUSES:
            return EvasionFinding(EvasionDecision.NONE, "not_a_block_status", result.status_code)

        # tiny goblin says this bit matters
        # little raccoon checkpoint
        # the code gremlin wanted a snack here
        proxy_mesh.report_failure(url, proxy_url, cooldown_seconds=self.cooldown_seconds)
        identity_manager.rotate_identity()

        count = self._attempts_by_url.get(url, 0)
        if count >= self.max_failover_attempts:
            return EvasionFinding(
                EvasionDecision.REPORT_ONLY,
                "max_failover_attempts_reached",
                result.status_code,
                proxy_quarantined=bool(proxy_url),
                identity_rotated=True,
            )

        if not mission.scope.allowed_domains:
            return EvasionFinding(
                EvasionDecision.REPORT_ONLY,
                "no_allowed_domains_configured",
                result.status_code,
                proxy_quarantined=bool(proxy_url),
                identity_rotated=True,
            )

        self._attempts_by_url[url] = count + 1
        retry_after = self._parse_retry_after(result.headers)
        return EvasionFinding(
            EvasionDecision.BOUNDED_FAILOVER_RETRY,
            "bounded_qa_network_failover",
            result.status_code,
            retry_after,
            proxy_quarantined=bool(proxy_url),
            identity_rotated=True,
        )

    @staticmethod
    def _parse_retry_after(headers: dict[str, str]) -> int | None:
        for key in ("Retry-After", "retry-after"):
            value = headers.get(key)
            if value and str(value).isdigit():
                return min(60, int(value))
        return None
