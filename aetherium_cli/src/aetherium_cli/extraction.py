from __future__ import annotations

import json
from typing import Any

from .models import ExtractedRecord, FetchResult, MissionConfig
from .parsers import parse_html
from .scoring import keyword_hits, relevance_score, tokenize
from .utils import normalize_url, sha256_text

TEXTUAL_TYPES = ("text/html", "application/xhtml+xml", "text/plain", "application/json", "application/ld+json", "application/xml", "text/xml")


def is_extractable_content_type(content_type: str) -> bool:
    lowered = content_type.lower().split(";", 1)[0].strip()
    if not lowered:
        return True
    return lowered in TEXTUAL_TYPES or lowered.endswith("+xml") or lowered.endswith("+json")


def extract_record(result: FetchResult, mission: MissionConfig) -> ExtractedRecord | None:
    if not result.ok or not is_extractable_content_type(result.content_type):
        return None

    text = result.text()
    content_type = result.content_type.lower()

    if "json" in content_type and not text.lstrip().startswith("<"):
        return _extract_json(result, text, mission)

    parsed = parse_html(text, base_url=result.final_url)
    clean_text = parsed.text
    if not mission.extraction.include_text:
        clean_text = ""
    elif len(clean_text) > mission.extraction.max_text_chars:
        clean_text = clean_text[: mission.extraction.max_text_chars].rstrip() + "…"

    combined_for_score = "\n".join([parsed.title or "", parsed.description or "", parsed.text])
    hits = keyword_hits(combined_for_score, mission.extraction.keywords)
    score = relevance_score(parsed.text, parsed.title, parsed.description, mission.extraction.keywords)

    canonical = parsed.canonical_url or result.final_url
    return ExtractedRecord(
        url=result.url,
        final_url=normalize_url(canonical),
        title=parsed.title,
        description=parsed.description,
        language=parsed.language,
        text=clean_text,
        json_ld=parsed.json_ld,
        links=parsed.links,
        emails=parsed.emails,
        detected_urls=parsed.detected_urls,
        word_count=len(tokenize(parsed.text)),
        keyword_hits=hits,
        relevance_score=score,
        content_hash=sha256_text(parsed.text or text),
    )


def _extract_json(result: FetchResult, text: str, mission: MissionConfig) -> ExtractedRecord:
    title = None
    description = None
    json_ld: list[dict[str, Any]] = []
    try:
        parsed = json.loads(text)
        if isinstance(parsed, dict):
            json_ld = [parsed]
            title = str(parsed.get("title") or parsed.get("name") or "") or None
            description = str(parsed.get("description") or "") or None
        elif isinstance(parsed, list):
            json_ld = [item for item in parsed if isinstance(item, dict)][:25]
    except json.JSONDecodeError:
        json_ld = []

    score = relevance_score(text, title, description, mission.extraction.keywords)
    hits = keyword_hits(text, mission.extraction.keywords)
    stored_text = text if mission.extraction.include_text else ""
    if len(stored_text) > mission.extraction.max_text_chars:
        stored_text = stored_text[: mission.extraction.max_text_chars].rstrip() + "…"

    return ExtractedRecord(
        url=result.url,
        final_url=normalize_url(result.final_url),
        title=title,
        description=description,
        language=None,
        text=stored_text,
        json_ld=json_ld,
        links=[],
        emails=[],
        detected_urls=[],
        word_count=len(tokenize(text)),
        keyword_hits=hits,
        relevance_score=score,
        content_hash=sha256_text(text),
    )
