from __future__ import annotations

from dataclasses import asdict, dataclass, field
from datetime import datetime, timezone
from typing import Any


def utc_now_iso() -> str:
    return datetime.now(timezone.utc).replace(microsecond=0).isoformat()


@dataclass(slots=True)
class ScopeConfig:
    allowed_domains: list[str] = field(default_factory=list)
    disallowed_domains: list[str] = field(default_factory=list)
    max_depth: int = 2
    max_pages: int = 100
    follow_external: bool = False


@dataclass(slots=True)
class PolicyConfig:
    respect_robots_txt: bool = True
    delay_seconds: float = 1.0
    timeout_seconds: int = 15
    max_retries: int = 2
    max_response_bytes: int = 2_000_000
    user_agent: str = "AetheriumCLI/0.2"


@dataclass(slots=True)
class DiscoveryConfig:
    use_sitemaps: bool = True
    max_sitemap_urls: int = 500


@dataclass(slots=True)
class ExtractionConfig:
    keywords: list[str] = field(default_factory=list)
    min_relevance: float = 0.0
    include_text: bool = True
    max_text_chars: int = 12_000


@dataclass(slots=True)
class OutputConfig:
    collection: str = "default"


@dataclass(slots=True)
class AuthConfig:
    login_url: str | None = None
    username_selector: str | None = None
    password_selector: str | None = None
    username: str | None = None
    password: str | None = None
    submit_selector: str | None = None
    success_selector: str | None = None
    session_name: str | None = None


@dataclass(slots=True)
class MissionConfig:
    name: str
    description: str
    seeds: list[str]
    scope: ScopeConfig = field(default_factory=ScopeConfig)
    policy: PolicyConfig = field(default_factory=PolicyConfig)
    discovery: DiscoveryConfig = field(default_factory=DiscoveryConfig)
    extraction: ExtractionConfig = field(default_factory=ExtractionConfig)
    output: OutputConfig = field(default_factory=OutputConfig)
    requires_js: bool = False
    captcha_bypass: bool = False
    privacy_extension_simulation: bool = False
    resilience_failover: bool = False
    max_failover_attempts: int = 1
    proxies: list[str] | list[dict[str, Any]] = field(default_factory=list)
    proxy_sticky_sessions: bool = True
    preferred_geo: str | None = None
    auth: AuthConfig | None = None

    @staticmethod
    def from_dict(data: dict[str, Any]) -> "MissionConfig":
        if not data.get("name"):
            raise ValueError("Mission file must include a non-empty 'name'.")
        if not data.get("seeds") or not isinstance(data["seeds"], list):
            raise ValueError("Mission file must include a non-empty 'seeds' array.")

        auth_data = data.get("auth")
        auth = AuthConfig(**auth_data) if isinstance(auth_data, dict) else None

        return MissionConfig(
            name=str(data["name"]),
            description=str(data.get("description", "")),
            seeds=[str(u) for u in data["seeds"]],
            scope=ScopeConfig(**data.get("scope", {})),
            policy=PolicyConfig(**data.get("policy", {})),
            discovery=DiscoveryConfig(**data.get("discovery", {})),
            extraction=ExtractionConfig(**data.get("extraction", {})),
            output=OutputConfig(**data.get("output", {})),
            requires_js=bool(data.get("requires_js", False)),
            captcha_bypass=bool(data.get("captcha_bypass", False)),
            privacy_extension_simulation=bool(data.get("privacy_extension_simulation", False)),
            resilience_failover=bool(data.get("resilience_failover", False)),
            max_failover_attempts=int(data.get("max_failover_attempts", 1)),
            proxies=data.get("proxies", []) or [],
            proxy_sticky_sessions=bool(data.get("proxy_sticky_sessions", True)),
            preferred_geo=data.get("preferred_geo"),
            auth=auth,
        )

    def to_dict(self, redact_secrets: bool = False) -> dict[str, Any]:
        auth = asdict(self.auth) if self.auth else None
        if redact_secrets and auth and auth.get("password") is not None:
            auth["password"] = "***"
        return {
            "name": self.name,
            "description": self.description,
            "seeds": self.seeds,
            "scope": asdict(self.scope),
            "policy": asdict(self.policy),
            "discovery": asdict(self.discovery),
            "extraction": asdict(self.extraction),
            "output": asdict(self.output),
            "requires_js": self.requires_js,
            "captcha_bypass": self.captcha_bypass,
            "privacy_extension_simulation": self.privacy_extension_simulation,
            "resilience_failover": self.resilience_failover,
            "max_failover_attempts": self.max_failover_attempts,
            "proxies": self.proxies,
            "proxy_sticky_sessions": self.proxy_sticky_sessions,
            "preferred_geo": self.preferred_geo,
            "auth": auth,
        }


@dataclass(slots=True)
class FrontierItem:
    priority: float
    url: str
    depth: int
    parent_url: str | None = None
    discovered_at: str = field(default_factory=utc_now_iso)


@dataclass(slots=True)
class FetchResult:
    url: str
    final_url: str
    status_code: int
    content_type: str
    headers: dict[str, str]
    body: bytes
    elapsed_ms: int
    error: str | None = None

    @property
    def ok(self) -> bool:
        return self.error is None and 200 <= self.status_code < 300

    def text(self) -> str:
        charset = "utf-8"
        ctype = self.content_type.lower()
        marker = "charset="
        if marker in ctype:
            charset = ctype.split(marker, 1)[1].split(";", 1)[0].strip() or charset
        try:
            return self.body.decode(charset, errors="replace")
        except LookupError:
            return self.body.decode("utf-8", errors="replace")


@dataclass(slots=True)
class ExtractedRecord:
    url: str
    final_url: str
    title: str | None
    description: str | None
    language: str | None
    text: str
    json_ld: list[dict[str, Any]]
    links: list[str]
    emails: list[str]
    detected_urls: list[str]
    word_count: int
    keyword_hits: dict[str, int]
    relevance_score: float
    content_hash: str
    fetched_at: str = field(default_factory=utc_now_iso)
