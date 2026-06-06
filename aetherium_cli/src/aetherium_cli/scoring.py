from __future__ import annotations

import math
import re
from collections import Counter

WORD_RE = re.compile(r"\b[\w'-]{2,}\b", re.UNICODE)


def tokenize(text: str) -> list[str]:
    return [m.group(0).lower() for m in WORD_RE.finditer(text)]


def keyword_hits(text: str, keywords: list[str]) -> dict[str, int]:
    if not keywords:
        return {}
    lowered = text.lower()
    hits: dict[str, int] = {}
    for keyword in keywords:
        key = keyword.strip().lower()
        if not key:
            continue
        if " " in key:
            hits[keyword] = lowered.count(key)
        else:
            hits[keyword] = len(re.findall(rf"\b{re.escape(key)}\b", lowered))
    return hits


def relevance_score(text: str, title: str | None, description: str | None, keywords: list[str]) -> float:
    if not keywords:
        return 1.0
    combined = "\n".join(part for part in [title or "", description or "", text] if part)
    hits = keyword_hits(combined, keywords)
    total_hits = sum(hits.values())
    if total_hits <= 0:
        return 0.0
    word_count = max(1, len(tokenize(combined)))
    density = total_hits / word_count
    title_boost = 0.0
    title_lower = (title or "").lower()
    for keyword in keywords:
        if keyword.lower() in title_lower:
            title_boost += 0.15
    raw = min(1.0, math.log1p(total_hits) / 3.0 + min(0.3, density * 15) + min(0.3, title_boost))
    return round(raw, 4)


def top_terms(text: str, limit: int = 20) -> dict[str, int]:
    stop = {
        "the", "and", "for", "with", "that", "this", "from", "are", "was", "were", "you", "your",
        "not", "have", "has", "but", "all", "can", "will", "more", "about", "into", "our", "their",
        "les", "des", "une", "dans", "pour", "avec", "sur", "par", "que", "qui", "est", "aux",
        "من", "في", "على", "إلى", "عن", "أن", "إن", "كان", "هذه", "هذا", "ذلك", "التي", "الذي",
    }
    words = [w for w in tokenize(text) if len(w) > 2 and w not in stop and not w.isdigit()]
    return dict(Counter(words).most_common(limit))
