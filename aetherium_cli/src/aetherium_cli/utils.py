from __future__ import annotations

import hashlib
import re
from urllib.parse import parse_qsl, urlencode, urljoin, urlparse, urlunparse

TRACKING_PARAMS_PREFIXES = ("utm_",)
TRACKING_PARAMS = {"fbclid", "gclid", "mc_cid", "mc_eid", "igshid"}


def domain_of(url: str) -> str:
    return urlparse(url).netloc.lower().split(":", 1)[0]


def scheme_of(url: str) -> str:
    return urlparse(url).scheme.lower()


def is_http_url(url: str) -> bool:
    return scheme_of(url) in {"http", "https"}


def normalize_url(url: str, base_url: str | None = None) -> str:
    if base_url:
        url = urljoin(base_url, url)
    parsed = urlparse(url)
    scheme = parsed.scheme.lower() or "https"
    netloc = parsed.netloc.lower()
    if scheme == "http" and netloc.endswith(":80"):
        netloc = netloc[:-3]
    if scheme == "https" and netloc.endswith(":443"):
        netloc = netloc[:-4]
    path = re.sub(r"/{2,}", "/", parsed.path or "/")
    query_pairs = []
    for key, value in parse_qsl(parsed.query, keep_blank_values=True):
        if key in TRACKING_PARAMS or any(key.startswith(prefix) for prefix in TRACKING_PARAMS_PREFIXES):
            continue
        query_pairs.append((key, value))
    query = urlencode(sorted(query_pairs), doseq=True)
    return urlunparse((scheme, netloc, path, "", query, ""))


def same_or_subdomain(candidate: str, root: str) -> bool:
    candidate = candidate.lower().strip(".")
    root = root.lower().strip(".")
    return candidate == root or candidate.endswith("." + root)


def allowed_by_scope(url: str, allowed: list[str], disallowed: list[str], follow_external: bool, seed_domains: set[str]) -> bool:
    if not is_http_url(url):
        return False
    domain = domain_of(url)
    if any(same_or_subdomain(domain, d) for d in disallowed):
        return False
    if allowed:
        return any(same_or_subdomain(domain, d) for d in allowed)
    if not follow_external:
        return any(same_or_subdomain(domain, d) for d in seed_domains)
    return True


def sha256_text(text: str) -> str:
    return hashlib.sha256(text.encode("utf-8", errors="ignore")).hexdigest()


def sha256_bytes(data: bytes) -> str:
    return hashlib.sha256(data).hexdigest()


def human_size(num: int) -> str:
    units = ["B", "KB", "MB", "GB"]
    value = float(num)
    for unit in units:
        if value < 1024 or unit == units[-1]:
            return f"{value:.1f} {unit}" if unit != "B" else f"{int(value)} {unit}"
        value /= 1024
    return f"{num} B"
