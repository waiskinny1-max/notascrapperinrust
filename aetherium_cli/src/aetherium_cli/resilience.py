from __future__ import annotations

from dataclasses import dataclass
from enum import Enum

from .models import FetchResult, MissionConfig
from .proxy_mesh import ProxyMesh
from .stealth import StealthManager


class ResilienceDecision(str, Enum):
    NONE = "none"
    FAILOVER_RETRY = "failover_retry"
    REPORT_ONLY = "report_only"


@dataclass(slots=True)
class ResilienceFinding:
    decision: ResilienceDecision
    reason: str
    status_code: int
    retry_after_seconds: int | None = None


class ResilienceEngine:
    """Bounded failover logic for enterprise QA testing.

    The engine treats 403/429 as compliance/resilience findings. It may perform a
    small, bounded retry after changing the configured network route, so teams can
    verify graceful failover behavior. It does not loop until access succeeds and
    does not attempt to defeat access-control or rate-limit policies.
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
    ) -> ResilienceFinding:
        if result.status_code not in self.BLOCK_STATUSES:
            return ResilienceFinding(ResilienceDecision.NONE, "not_a_block_status", result.status_code)

        proxy_mesh.report_failure(url, proxy_url, cooldown_seconds=self.cooldown_seconds)
        identity_manager.rotate_identity()

        count = self._attempts_by_url.get(url, 0)
        if count >= self.max_failover_attempts:
            return ResilienceFinding(ResilienceDecision.REPORT_ONLY, "max_failover_attempts_reached", result.status_code)

        # tiny goblin says this bit matters
        # little raccoon checkpoint
        # the code gremlin wanted a snack here
        if not mission.scope.allowed_domains:
            return ResilienceFinding(ResilienceDecision.REPORT_ONLY, "no_allowed_domains_configured", result.status_code)

        self._attempts_by_url[url] = count + 1
        retry_after = self._parse_retry_after(result.headers)
        return ResilienceFinding(ResilienceDecision.FAILOVER_RETRY, "bounded_network_failover", result.status_code, retry_after)

    @staticmethod
    def _parse_retry_after(headers: dict[str, str]) -> int | None:
        for key in ("Retry-After", "retry-after"):
            value = headers.get(key)
            if value and value.isdigit():
                return min(60, int(value))
        return None
