from __future__ import annotations

import csv
import json
import sqlite3
import uuid
from dataclasses import asdict
from pathlib import Path
from typing import Any, Iterable

from .models import ExtractedRecord, MissionConfig, utc_now_iso

SCHEMA = """
PRAGMA journal_mode=WAL;
CREATE TABLE IF NOT EXISTS missions (
    id TEXT PRIMARY KEY,
    name TEXT NOT NULL,
    description TEXT,
    config_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    started_at TEXT,
    finished_at TEXT,
    status TEXT NOT NULL,
    pages_attempted INTEGER NOT NULL DEFAULT 0,
    pages_stored INTEGER NOT NULL DEFAULT 0,
    errors INTEGER NOT NULL DEFAULT 0
);
CREATE TABLE IF NOT EXISTS pages (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL,
    url TEXT NOT NULL,
    final_url TEXT NOT NULL,
    title TEXT,
    description TEXT,
    language TEXT,
    word_count INTEGER NOT NULL,
    relevance_score REAL NOT NULL,
    content_hash TEXT NOT NULL,
    status_code INTEGER,
    content_type TEXT,
    elapsed_ms INTEGER,
    fetched_at TEXT NOT NULL,
    UNIQUE(mission_id, final_url),
    FOREIGN KEY(mission_id) REFERENCES missions(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS records (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL,
    page_id INTEGER NOT NULL,
    collection TEXT NOT NULL,
    payload_json TEXT NOT NULL,
    created_at TEXT NOT NULL,
    FOREIGN KEY(mission_id) REFERENCES missions(id) ON DELETE CASCADE,
    FOREIGN KEY(page_id) REFERENCES pages(id) ON DELETE CASCADE
);
CREATE TABLE IF NOT EXISTS fetch_errors (
    id INTEGER PRIMARY KEY AUTOINCREMENT,
    mission_id TEXT NOT NULL,
    url TEXT NOT NULL,
    error TEXT NOT NULL,
    status_code INTEGER,
    created_at TEXT NOT NULL,
    FOREIGN KEY(mission_id) REFERENCES missions(id) ON DELETE CASCADE
);
CREATE INDEX IF NOT EXISTS idx_pages_mission_score ON pages(mission_id, relevance_score DESC);
CREATE INDEX IF NOT EXISTS idx_records_mission ON records(mission_id);
CREATE INDEX IF NOT EXISTS idx_errors_mission ON fetch_errors(mission_id);
"""


class Storage:
    def __init__(self, path: str | Path) -> None:
        self.path = Path(path)
        self.path.parent.mkdir(parents=True, exist_ok=True)
        self.conn = sqlite3.connect(str(self.path), timeout=30)
        self.conn.row_factory = sqlite3.Row
        self.conn.execute("PRAGMA foreign_keys=ON")
        self.conn.executescript(SCHEMA)
        self.conn.commit()

    def close(self) -> None:
        self.conn.close()

    def create_mission(self, mission: MissionConfig, mission_id: str | None = None, status: str = "created") -> str:
        mission_id = mission_id or uuid.uuid4().hex[:12]
        self.conn.execute(
            "INSERT INTO missions(id, name, description, config_json, created_at, status) VALUES (?, ?, ?, ?, ?, ?)",
            (mission_id, mission.name, mission.description, json.dumps(mission.to_dict(), ensure_ascii=False), utc_now_iso(), status),
        )
        self.conn.commit()
        return mission_id

    def ensure_mission(self, mission: MissionConfig, mission_id: str | None = None) -> str:
        if mission_id and self.get_mission(mission_id):
            return mission_id
        return self.create_mission(mission, mission_id=mission_id)

    def mark_started(self, mission_id: str) -> None:
        self.conn.execute("UPDATE missions SET started_at = COALESCE(started_at, ?), status = ? WHERE id = ?", (utc_now_iso(), "running", mission_id))
        self.conn.commit()

    def mark_finished(self, mission_id: str, status: str = "finished") -> None:
        self.conn.execute("UPDATE missions SET finished_at = ?, status = ? WHERE id = ?", (utc_now_iso(), status, mission_id))
        self.conn.commit()

    def set_status(self, mission_id: str, status: str) -> None:
        self.conn.execute("UPDATE missions SET status = ? WHERE id = ?", (status, mission_id))
        self.conn.commit()

    def get_status(self, mission_id: str) -> str | None:
        row = self.get_mission(mission_id)
        return str(row["status"]) if row else None

    def increment_attempted(self, mission_id: str) -> None:
        self.conn.execute("UPDATE missions SET pages_attempted = pages_attempted + 1 WHERE id = ?", (mission_id,))

    def increment_stored(self, mission_id: str) -> None:
        self.conn.execute("UPDATE missions SET pages_stored = pages_stored + 1 WHERE id = ?", (mission_id,))

    def log_error(self, mission_id: str, url: str, error: str, status_code: int = 0) -> None:
        self.conn.execute(
            "INSERT INTO fetch_errors(mission_id, url, error, status_code, created_at) VALUES (?, ?, ?, ?, ?)",
            (mission_id, url, error[:1000], status_code, utc_now_iso()),
        )
        self.conn.execute("UPDATE missions SET errors = errors + 1 WHERE id = ?", (mission_id,))
        self.conn.commit()

    def store_record(self, mission_id: str, record: ExtractedRecord, collection: str, status_code: int, content_type: str, elapsed_ms: int) -> int | None:
        payload = asdict(record)
        try:
            cur = self.conn.execute(
                """
                INSERT INTO pages(mission_id, url, final_url, title, description, language, word_count, relevance_score,
                                  content_hash, status_code, content_type, elapsed_ms, fetched_at)
                VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
                """,
                (
                    mission_id,
                    record.url,
                    record.final_url,
                    record.title,
                    record.description,
                    record.language,
                    record.word_count,
                    record.relevance_score,
                    record.content_hash,
                    status_code,
                    content_type,
                    elapsed_ms,
                    record.fetched_at,
                ),
            )
            page_id = int(cur.lastrowid)
        except sqlite3.IntegrityError:
            return None

        self.conn.execute(
            "INSERT INTO records(mission_id, page_id, collection, payload_json, created_at) VALUES (?, ?, ?, ?, ?)",
            (mission_id, page_id, collection, json.dumps(payload, ensure_ascii=False), utc_now_iso()),
        )
        self.increment_stored(mission_id)
        self.conn.commit()
        return page_id

    def list_missions(self) -> list[sqlite3.Row]:
        return list(self.conn.execute("SELECT * FROM missions ORDER BY created_at DESC"))

    def get_mission(self, mission_id: str) -> sqlite3.Row | None:
        return self.conn.execute("SELECT * FROM missions WHERE id = ?", (mission_id,)).fetchone()

    def load_mission_config(self, mission_id: str) -> MissionConfig | None:
        row = self.get_mission(mission_id)
        if not row:
            return None
        return MissionConfig.from_dict(json.loads(row["config_json"]))

    def list_pages(self, mission_id: str, limit: int = 20) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM pages WHERE mission_id = ? ORDER BY relevance_score DESC, fetched_at DESC LIMIT ?",
                (mission_id, limit),
            )
        )

    def list_errors(self, mission_id: str, limit: int = 50) -> list[sqlite3.Row]:
        return list(
            self.conn.execute(
                "SELECT * FROM fetch_errors WHERE mission_id = ? ORDER BY created_at DESC LIMIT ?",
                (mission_id, limit),
            )
        )

    def list_records(self, mission_id: str, limit: int = 100, offset: int = 0) -> list[dict[str, Any]]:
        rows = self.conn.execute(
            "SELECT payload_json FROM records WHERE mission_id = ? ORDER BY id ASC LIMIT ? OFFSET ?",
            (mission_id, limit, offset),
        )
        return [json.loads(row["payload_json"]) for row in rows]

    def stats(self) -> dict[str, Any]:
        row = self.conn.execute(
            """
            SELECT
              (SELECT COUNT(*) FROM missions) AS missions,
              (SELECT COUNT(*) FROM pages) AS pages,
              (SELECT COUNT(*) FROM records) AS records,
              (SELECT COUNT(*) FROM fetch_errors) AS errors
            """
        ).fetchone()
        return dict(row)

    def mission_stats(self, mission_id: str) -> dict[str, Any] | None:
        row = self.get_mission(mission_id)
        if not row:
            return None
        return {
            "id": row["id"],
            "name": row["name"],
            "status": row["status"],
            "pages_attempted": row["pages_attempted"],
            "pages_stored": row["pages_stored"],
            "errors": row["errors"],
            "created_at": row["created_at"],
            "started_at": row["started_at"],
            "finished_at": row["finished_at"],
        }

    def iter_records(self, mission_id: str) -> Iterable[dict[str, Any]]:
        for row in self.conn.execute("SELECT payload_json FROM records WHERE mission_id = ? ORDER BY id ASC", (mission_id,)):
            yield json.loads(row["payload_json"])

    def export_jsonl(self, mission_id: str, out_path: str | Path) -> int:
        count = 0
        with Path(out_path).open("w", encoding="utf-8") as f:
            for payload in self.iter_records(mission_id):
                f.write(json.dumps(payload, ensure_ascii=False) + "\n")
                count += 1
        return count

    def export_csv(self, mission_id: str, out_path: str | Path) -> int:
        fields = ["url", "final_url", "title", "description", "language", "word_count", "relevance_score", "content_hash", "fetched_at"]
        count = 0
        with Path(out_path).open("w", newline="", encoding="utf-8") as f:
            writer = csv.DictWriter(f, fieldnames=fields)
            writer.writeheader()
            for payload in self.iter_records(mission_id):
                writer.writerow({key: payload.get(key) for key in fields})
                count += 1
        return count

    def clean(self, mission_id: str | None = None) -> None:
        if mission_id:
            self.conn.execute("DELETE FROM records WHERE mission_id = ?", (mission_id,))
            self.conn.execute("DELETE FROM pages WHERE mission_id = ?", (mission_id,))
            self.conn.execute("DELETE FROM fetch_errors WHERE mission_id = ?", (mission_id,))
            self.conn.execute("DELETE FROM missions WHERE id = ?", (mission_id,))
        else:
            self.conn.execute("DELETE FROM missions")
            self.conn.execute("DELETE FROM pages")
            self.conn.execute("DELETE FROM records")
            self.conn.execute("DELETE FROM fetch_errors")
        self.conn.commit()
