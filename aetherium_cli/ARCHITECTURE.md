# Architecture

Aetherium CLI is a reduced, CLI-only implementation of the broader Aetherium blueprint.

## Included layers

| Blueprint layer | CLI implementation |
|---|---|
| Interface | CLI commands only |
| Orchestration | Mission runner, frontier loop, SQLite state |
| Intelligence | Deterministic relevance scoring and link prioritization |
| Enrichment | Keyword hits, word counts, email/URL detection, JSON-LD collection |
| Extraction | HTML text extraction, metadata extraction, JSON extraction |
| Navigation | Priority frontier, sitemap discovery, scope filtering |
| Acquisition | Polite HTTP client with retries, rate limits, robots.txt support |
| Infrastructure | Local process + local SQLite database |

## Excluded layers/features

The following were intentionally not implemented:

- Dashboard / web UI
- REST API
- GraphQL API
- WebSocket API
- Browser stealth or fingerprint spoofing
- Synthetic identities/personas
- CAPTCHA bypass or solver integrations
- Proxy rotation / evasion mesh
- Credential or authentication automation
- Form automation for restricted areas

## Runtime flow

```text
mission.json
   │
   ▼
CLI run command
   │
   ▼
MissionRunner
   │
   ├─ seeds + optional sitemaps → Frontier
   ├─ Frontier item → PoliteHttpClient
   ├─ FetchResult → ExtractedRecord
   ├─ ExtractedRecord → SQLite pages/records
   └─ Extracted links → Frontier until max_pages/max_depth
```

## Data model

SQLite tables:

- `missions`
- `pages`
- `records`
- `fetch_errors`

Records store the full extracted payload as JSON for flexible export.
