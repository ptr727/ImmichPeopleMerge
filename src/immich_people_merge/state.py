"""SQLite state kept in the config directory."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

MIGRATIONS: list[str] = [
    """
    CREATE TABLE merge_journal (
        id INTEGER PRIMARY KEY,
        created_at TEXT,
        anchor_person_id TEXT,
        payload_json TEXT,
        outcome TEXT
    );
    CREATE TABLE immich_config_changes (
        id INTEGER PRIMARY KEY,
        created_at TEXT,
        path TEXT,
        before_json TEXT,
        after_json TEXT,
        outcome TEXT
    );
    CREATE TABLE settings_audit (
        id INTEGER PRIMARY KEY,
        created_at TEXT,
        before_json TEXT,
        after_json TEXT
    );
    """,
]


def open_state(config_dir: Path) -> sqlite3.Connection:
    """Open state.db and apply any migrations not yet recorded."""
    config_dir.mkdir(parents=True, exist_ok=True)
    conn = sqlite3.connect(config_dir / "state.db")
    conn.execute("CREATE TABLE IF NOT EXISTS schema_version (version INTEGER NOT NULL)")
    row = conn.execute("SELECT MAX(version) FROM schema_version").fetchone()
    current: int = row[0] or 0
    for index, script in enumerate(MIGRATIONS[current:], start=current + 1):
        # One script per migration keeps the schema change and its version row in a single transaction.
        conn.executescript(f"BEGIN;{script}INSERT INTO schema_version (version) VALUES ({index});COMMIT;")
    return conn


def _now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_settings_change(config_dir: Path, before: dict[str, Any], after: dict[str, Any]) -> None:
    """Append one tool settings change to settings_audit."""
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute(
            "INSERT INTO settings_audit (created_at, before_json, after_json) VALUES (?, ?, ?)",
            (_now(), json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True)),
        )


def record_config_change(config_dir: Path, path: str, before: object, after: object, outcome: str) -> int:
    """Append one Immich settings change to immich_config_changes and return its id."""
    with closing(open_state(config_dir)) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO immich_config_changes (created_at, path, before_json, after_json, outcome) "
            "VALUES (?, ?, ?, ?, ?)",
            (_now(), path, json.dumps(before), json.dumps(after), outcome),
        )
        return int(cursor.lastrowid or 0)


def config_changes(config_dir: Path, limit: int = 50) -> list[dict[str, Any]]:
    """Return the newest Immich settings changes, newest first."""
    with closing(open_state(config_dir)) as conn:
        rows = conn.execute(
            "SELECT id, created_at, path, before_json, after_json, outcome FROM immich_config_changes "
            "ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [
        {
            "id": row[0],
            "created_at": row[1],
            "path": row[2],
            "before": json.loads(row[3]),
            "after": json.loads(row[4]),
            "outcome": row[5],
        }
        for row in rows
    ]


def set_config_change_outcome(config_dir: Path, change_id: int, outcome: str) -> None:
    """Replace the outcome of a recorded Immich settings change."""
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute("UPDATE immich_config_changes SET outcome = ? WHERE id = ?", (outcome, change_id))
