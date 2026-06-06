from __future__ import annotations

import asyncio
import json
import platform
from dataclasses import asdict
import sys
from pathlib import Path
from typing import Optional

import typer

from . import __version__
from .api import serve as serve_api
from .config import load_mission, save_mission
from .engine import MissionEngine
from .models import DiscoveryConfig, ExtractionConfig, MissionConfig, OutputConfig, PolicyConfig, ScopeConfig
from .storage import Storage
from .utils import domain_of

app = typer.Typer(name="aetherium", help="CLI knowledge acquisition engine")


@app.callback()
def callback(
    version: Optional[bool] = typer.Option(None, "--version", help="Show version and exit."),
) -> None:
    if version:
        typer.echo(f"aetherium-cli {__version__}")
        raise typer.Exit()


@app.command("init")
def init_command(
    path: Path = typer.Argument(..., help="Mission JSON file path to create"),
    seed: list[str] = typer.Option(..., "--seed", help="Seed URL. Repeat for multiple seeds."),
    keyword: list[str] = typer.Option([], "--keyword", help="Keyword for relevance scoring."),
    name: str = typer.Option("aetherium mission", "--name", help="Mission name"),
    description: str = typer.Option("", "--description", help="Mission description"),
    max_pages: int = typer.Option(50, "--max-pages"),
    max_depth: int = typer.Option(2, "--max-depth"),
    allow_domain: list[str] = typer.Option([], "--allow-domain", help="Allowed domain. Repeat for multiple domains."),
    follow_external: bool = typer.Option(False, "--follow-external"),
    delay: float = typer.Option(1.0, "--delay", help="Per-domain delay in seconds"),
    requires_js: bool = typer.Option(False, "--requires-js", help="Use Playwright render path for JS-heavy sites."),
) -> None:
    allowed = allow_domain
    if not allowed and not follow_external:
        allowed = sorted({domain_of(url) for url in seed})
    mission = MissionConfig(
        name=name,
        description=description,
        seeds=seed,
        scope=ScopeConfig(
            allowed_domains=allowed,
            max_depth=max_depth,
            max_pages=max_pages,
            follow_external=follow_external,
        ),
        policy=PolicyConfig(delay_seconds=delay),
        discovery=DiscoveryConfig(use_sitemaps=True, max_sitemap_urls=max(100, max_pages * 5)),
        extraction=ExtractionConfig(keywords=keyword, min_relevance=0.0, include_text=True),
        output=OutputConfig(collection="default"),
        requires_js=requires_js,
    )
    save_mission(path, mission)
    typer.echo(f"Created mission file: {path}")


@app.command("run")
def run_command(
    mission: Path = typer.Argument(..., help="Mission JSON file"),
    db: Path = typer.Option(Path("aetherium.db"), "--db", help="SQLite database path"),
    verbose: bool = typer.Option(False, "--verbose", "-v"),
    sessions_dir: Path = typer.Option(Path("sessions"), "--sessions-dir"),
) -> None:
    cfg = load_mission(mission)
    storage = Storage(db)
    try:
        summary = asyncio.run(MissionEngine(cfg, storage, verbose=verbose, sessions_dir=str(sessions_dir)).run())
    finally:
        storage.close()
    typer.echo(json.dumps(asdict(summary), indent=2, ensure_ascii=False))


@app.command("serve")
def serve_command(
    db: Path = typer.Option(Path("aetherium.db"), "--db", help="SQLite database path"),
    host: str = typer.Option("127.0.0.1", "--host"),
    port: int = typer.Option(8000, "--port"),
    sessions_dir: Path = typer.Option(Path("sessions"), "--sessions-dir"),
) -> None:
    """Start REST, GraphQL, and WebSocket API server. No dashboard is served."""
    serve_api(db_path=str(db), host=host, port=port, sessions_dir=str(sessions_dir))


@app.command("list")
def list_command(db: Path = typer.Option(Path("aetherium.db"), "--db")) -> None:
    storage = Storage(db)
    try:
        rows = storage.list_missions()
    finally:
        storage.close()
    if not rows:
        typer.echo("No missions found.")
        return
    typer.echo(f"{'ID':<14} {'STATUS':<12} {'PAGES':>7} {'ERRORS':>7}  NAME")
    for row in rows:
        typer.echo(f"{row['id']:<14} {row['status']:<12} {row['pages_stored']:>7} {row['errors']:>7}  {row['name']}")


@app.command("show")
def show_command(
    mission_id: str = typer.Argument(...),
    db: Path = typer.Option(Path("aetherium.db"), "--db"),
    limit: int = typer.Option(20, "--limit"),
) -> None:
    storage = Storage(db)
    try:
        mission = storage.get_mission(mission_id)
        rows = storage.list_pages(mission_id, limit)
    finally:
        storage.close()
    if mission is None:
        typer.echo(f"Mission not found: {mission_id}", err=True)
        raise typer.Exit(1)
    if not rows:
        typer.echo("No pages stored for this mission.")
        return
    typer.echo(f"Mission: {mission['name']} ({mission['id']})")
    for row in rows:
        title = (row["title"] or "").replace("\n", " ")[:90]
        typer.echo(f"- score={row['relevance_score']:.3f} words={row['word_count']:<5} {title}")
        typer.echo(f"  {row['final_url']}")


@app.command("export")
def export_command(
    mission_id: str = typer.Argument(...),
    db: Path = typer.Option(Path("aetherium.db"), "--db"),
    format_: str = typer.Option("jsonl", "--format", help="jsonl or csv"),
    out: Path = typer.Option(..., "--out", help="Output path"),
) -> None:
    if format_ not in {"jsonl", "csv"}:
        typer.echo("--format must be jsonl or csv", err=True)
        raise typer.Exit(2)
    storage = Storage(db)
    try:
        if storage.get_mission(mission_id) is None:
            typer.echo(f"Mission not found: {mission_id}", err=True)
            raise typer.Exit(1)
        count = storage.export_jsonl(mission_id, out) if format_ == "jsonl" else storage.export_csv(mission_id, out)
    finally:
        storage.close()
    typer.echo(f"Exported {count} record(s) to {out}")


@app.command("stats")
def stats_command(db: Path = typer.Option(Path("aetherium.db"), "--db")) -> None:
    storage = Storage(db)
    try:
        stats = storage.stats()
    finally:
        storage.close()
    typer.echo(json.dumps(stats, indent=2))


@app.command("clean")
def clean_command(
    db: Path = typer.Option(Path("aetherium.db"), "--db"),
    mission_id: Optional[str] = typer.Option(None, "--mission-id"),
    yes: bool = typer.Option(False, "--yes", help="Confirm deletion"),
) -> None:
    if not yes:
        typer.echo("Refusing to delete without --yes.", err=True)
        raise typer.Exit(2)
    storage = Storage(db)
    try:
        storage.clean(mission_id)
    finally:
        storage.close()
    typer.echo("Deleted requested data.")


@app.command("doctor")
def doctor_command() -> None:
    info = {
        "aetherium_cli": __version__,
        "python": sys.version.split()[0],
        "platform": platform.platform(),
        "sqlite_available": True,
        "working_directory": str(Path.cwd()),
    }
    optional = ["fastapi", "uvicorn", "strawberry", "curl_cffi", "playwright", "ai_captcha_bypass"]
    info["optional_dependencies"] = {}
    for name in optional:
        try:
            __import__(name)
            info["optional_dependencies"][name] = True
        except Exception:
            info["optional_dependencies"][name] = False
    typer.echo(json.dumps(info, indent=2))


def main() -> None:
    app()


if __name__ == "__main__":
    main()
