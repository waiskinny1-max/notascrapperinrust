from __future__ import annotations

import xml.etree.ElementTree as ET
from urllib.parse import urlparse, urlunparse

from .http_client import PoliteHttpClient
from .utils import normalize_url


def candidate_sitemaps(seed_url: str, client: PoliteHttpClient) -> list[str]:
    parsed = urlparse(seed_url)
    base = urlunparse((parsed.scheme, parsed.netloc, "", "", "", ""))
    candidates = [normalize_url("/sitemap.xml", base)]
    for sitemap_url in client.robots.sitemaps(seed_url):
        try:
            candidates.append(normalize_url(sitemap_url, base))
        except Exception:
            continue
    return sorted(set(candidates))


def discover_sitemap_urls(seed_url: str, client: PoliteHttpClient, max_urls: int = 500) -> list[str]:
    out: list[str] = []
    seen_sitemaps: set[str] = set()
    queue = candidate_sitemaps(seed_url, client)

    while queue and len(out) < max_urls:
        sitemap_url = queue.pop(0)
        if sitemap_url in seen_sitemaps:
            continue
        seen_sitemaps.add(sitemap_url)
        result = client.fetch(sitemap_url)
        if not result.ok:
            continue
        text = result.text()
        try:
            root = ET.fromstring(text)
        except ET.ParseError:
            continue

        for loc in root.findall(".//{*}loc"):
            if not loc.text:
                continue
            value = loc.text.strip()
            if value.lower().endswith(".xml") and len(seen_sitemaps) < 20:
                queue.append(normalize_url(value))
            else:
                out.append(normalize_url(value))
                if len(out) >= max_urls:
                    break
    return sorted(set(out))[:max_urls]
