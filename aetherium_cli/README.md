# Aetherium CLI

CLI-first knowledge acquisition engine with SQLite storage, mission JSON configs, optional FastAPI server, optional GraphQL querying, WebSocket crawl events, and a Playwright render path for JavaScript-heavy pages.

No web dashboard/UI is included.

## Boundary note

This package does **not** implement anti-detection bypasses, CAPTCHA circumvention, Cloudflare/Akamai evasion, synthetic browser fingerprint forgery, or ban-evasion proxy retry loops. The included modules provide safe equivalents:

- normal browser-like header management,
- proxy routing/cooldown plumbing,
- CAPTCHA detection and manual-intervention events,
- JS rendering for pages that legitimately require JavaScript,
- login/session persistence for sites where the operator has authorized credentials.

## Install locally

```bash
cd aetherium_cli
python -m pip install -e .
python -m playwright install
```

Or install from requirements:

```bash
python -m pip install -r requirements.txt
python -m playwright install
```

## Core CLI commands

```bash
aetherium init mission.json --seed https://example.org --keyword example --max-pages 30 --max-depth 2
aetherium run mission.json --db aetherium.db
aetherium list --db aetherium.db
aetherium show <mission_id> --db aetherium.db --limit 20
aetherium export <mission_id> --db aetherium.db --format jsonl --out results.jsonl
aetherium stats --db aetherium.db
aetherium doctor
```

## API server

```bash
aetherium serve --db aetherium.db --host 127.0.0.1 --port 8000
```

Endpoints:

- `POST /api/v1/missions`
- `POST /api/v1/missions/from-file`
- `GET /api/v1/missions`
- `GET /api/v1/missions/{mission_id}/status`
- `POST /api/v1/missions/{mission_id}/run`
- `POST /api/v1/missions/{mission_id}/pause`
- `POST /api/v1/missions/{mission_id}/resume`
- `GET /api/v1/missions/{mission_id}/results`
- `WebSocket /ws/events`
- `GraphQL /graphql`

## Advanced mission fields

See `examples/mission.advanced.example.json`.

```json
{
  "requires_js": true,
  "captcha_bypass": true,
  "proxies": [{"url": "http://user:pass@127.0.0.1:8080", "geo": "US"}],
  "proxy_sticky_sessions": true,
  "preferred_geo": "US",
  "auth": {
    "login_url": "https://example.org/login",
    "username_selector": "input[name='username']",
    "password_selector": "input[name='password']",
    "username": "YOUR_USERNAME",
    "password": "YOUR_PASSWORD",
    "submit_selector": "button[type='submit']",
    "success_selector": "nav .account",
    "session_name": "example_org"
  }
}
```

## Updated file tree

```text
aetherium_cli/
├── examples/
│   ├── mission.example.json
│   └── mission.advanced.example.json
├── scripts/
│   └── local_fixture_server.py
├── src/aetherium_cli/
│   ├── __init__.py
│   ├── api.py
│   ├── auth_manager.py
│   ├── browser_pool.py
│   ├── captcha_solver.py
│   ├── cli.py
│   ├── config.py
│   ├── discovery.py
│   ├── engine.py
│   ├── events.py
│   ├── extraction.py
│   ├── frontier.py
│   ├── http_client.py
│   ├── main.py
│   ├── models.py
│   ├── orchestrator.py
│   ├── parsers.py
│   ├── proxy_mesh.py
│   ├── rate_limit.py
│   ├── robots.py
│   ├── scoring.py
│   ├── sitemap.py
│   ├── stealth.py
│   ├── storage.py
│   └── utils.py
├── tests/
│   ├── test_parsers.py
│   └── test_utils.py
├── ARCHITECTURE.md
├── Makefile
├── README.md
├── pyproject.toml
└── requirements.txt
```


## Compliance/Resilience QA Mode

This build supports safe enterprise QA workflows without a dashboard:

- Fast Path uses `curl_cffi` with `impersonate="chrome120"` when installed, so teams can validate acceptance of a standard modern Chrome TLS/HTTP2 handshake.
- Render Path uses Playwright for JavaScript-heavy pages and authorized login/session persistence.
- `privacy_extension_simulation: true` injects a limited privacy-mode script that normalizes `hardwareConcurrency`, `deviceMemory`, and `doNotTrack` for UI compatibility testing. It does not hide automation markers or forge anti-bot fingerprints.
- CAPTCHA handling detects challenges and emits accessibility findings. Automatic CAPTCHA solving/injection is not implemented.
- `resilience_failover: true` treats 403/429 responses as QA findings and can perform one bounded network failover retry inside configured `allowed_domains`. It does not run evasion loops.

See `examples/mission.compliance.example.json`.

## Safe WAF validation boundary

This build supports compliance-oriented WAF resilience validation without
implementing access-control bypass. It includes Chrome TLS handshake validation
via `curl_cffi`, Playwright rendering, CAPTCHA detection/reporting, and bounded
network failover logging for 403/429 responses inside configured mission scopes.

It intentionally does not implement CAPTCHA token injection, Playwright
anti-detection marker stripping, or loop-until-success proxy rotation. Those
behaviors are represented as reportable findings so SOC, QA, and accessibility
teams can validate controls without shipping generalized evasion logic.
