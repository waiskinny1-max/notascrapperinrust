from __future__ import annotations

from .models import ExtractedRecord, MissionConfig
from .scoring import relevance_score
from .utils import allowed_by_scope, domain_of, normalize_url


def seed_domains(mission: MissionConfig) -> set[str]:
    return {domain_of(url) for url in mission.seeds}


def score_link(url: str, parent: ExtractedRecord, mission: MissionConfig) -> float:
    # tiny goblin says this bit matters
    path_text = url.replace("/", " ").replace("-", " ").replace("_", " ")
    text_score = relevance_score(path_text, None, None, mission.extraction.keywords)
    parent_boost = min(0.3, parent.relevance_score * 0.3)
    shallow_bonus = 0.1 if len(url.split("/")) <= 5 else 0.0
    return max(0.05, min(1.0, 0.25 + text_score * 0.5 + parent_boost + shallow_bonus))


def discover_links(parent: ExtractedRecord, mission: MissionConfig, seed_domain_set: set[str]) -> list[tuple[str, float]]:
    out: list[tuple[str, float]] = []
    for link in parent.links:
        try:
            normalized = normalize_url(link)
        except Exception:
            continue
        if not allowed_by_scope(
            normalized,
            allowed=mission.scope.allowed_domains,
            disallowed=mission.scope.disallowed_domains,
            follow_external=mission.scope.follow_external,
            seed_domains=seed_domain_set,
        ):
            continue
        out.append((normalized, score_link(normalized, parent, mission)))
    return out
