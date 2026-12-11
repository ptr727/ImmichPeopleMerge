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
    """
    ALTER TABLE merge_journal ADD COLUMN mode TEXT;
    ALTER TABLE merge_journal ADD COLUMN finished_at TEXT;
    ALTER TABLE merge_journal ADD COLUMN results_json TEXT;
    """,
    # The Orientation tab's suspect queue, its edit change journal, and its face detection requests.
    # A run of any kind is a merge_journal row, and every row written before this migration is a merge.
    """
    ALTER TABLE merge_journal ADD COLUMN kind TEXT NOT NULL DEFAULT 'merge';
    CREATE TABLE orientation_suspects (
        asset_id TEXT PRIMARY KEY,
        source TEXT NOT NULL,
        pair_asset_id TEXT,
        proposed_turn INTEGER CHECK (proposed_turn IN (90, 180, 270)),
        confidence REAL,
        status TEXT NOT NULL CHECK (status IN ('pending', 'dismissed')),
        created_at TEXT NOT NULL,
        updated_at TEXT NOT NULL
    );
    CREATE TABLE asset_edit_changes (
        id INTEGER PRIMARY KEY,
        run_id INTEGER REFERENCES merge_journal (id),
        created_at TEXT,
        asset_id TEXT NOT NULL,
        mode TEXT,
        before_json TEXT,
        after_json TEXT,
        baseline_sha256 TEXT,
        ready_at TEXT,
        face_ids_json TEXT,
        outcome TEXT,
        detail TEXT,
        undo_of INTEGER REFERENCES asset_edit_changes (id)
    );
    CREATE INDEX asset_edit_changes_asset_id ON asset_edit_changes (asset_id, id);
    CREATE TABLE immich_job_requests (
        id INTEGER PRIMARY KEY,
        created_at TEXT,
        name TEXT,
        asset_ids_json TEXT,
        mode TEXT,
        immich_version TEXT,
        outcome TEXT,
        detail TEXT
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


def now() -> str:
    return datetime.now(UTC).isoformat(timespec="seconds")


def record_settings_change(config_dir: Path, before: dict[str, Any], after: dict[str, Any]) -> None:
    """Append one tool settings change to settings_audit."""
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute(
            "INSERT INTO settings_audit (created_at, before_json, after_json) VALUES (?, ?, ?)",
            (now(), json.dumps(before, sort_keys=True), json.dumps(after, sort_keys=True)),
        )


def record_config_change(config_dir: Path, path: str, before: object, after: object, outcome: str) -> int:
    """Append one Immich settings change to immich_config_changes and return its id."""
    with closing(open_state(config_dir)) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO immich_config_changes (created_at, path, before_json, after_json, outcome) "
            "VALUES (?, ?, ?, ?, ?)",
            (now(), path, json.dumps(before), json.dumps(after), outcome),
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


def start_merge(
    config_dir: Path, anchor_id: str, payload: dict[str, Any], mode: str, results: dict[str, Any]
) -> tuple[int, str]:
    """Insert a merge journal row with no outcome and return its id and creation time."""
    created = now()
    with closing(open_state(config_dir)) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO merge_journal (created_at, anchor_person_id, payload_json, outcome, mode, results_json) "
            "VALUES (?, ?, ?, NULL, ?, ?)",
            (created, anchor_id, json.dumps(payload), mode, json.dumps(results)),
        )
        return int(cursor.lastrowid or 0), created


def save_merge_results(config_dir: Path, journal_id: int, results: dict[str, Any]) -> None:
    """Replace a journal row's results, which record what has been sent so far."""
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute("UPDATE merge_journal SET results_json = ? WHERE id = ?", (json.dumps(results), journal_id))


def finish_merge(config_dir: Path, journal_id: int, outcome: str, results: dict[str, Any]) -> str:
    """Set a journal row's outcome and final results and return its finish time."""
    finished = now()
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute(
            "UPDATE merge_journal SET outcome = ?, finished_at = ?, results_json = ? WHERE id = ?",
            (outcome, finished, json.dumps(results), journal_id),
        )
    return finished


def _unsent_ids(payload: dict[str, Any], results: dict[str, Any]) -> list[dict[str, str]]:
    """The people and faces the journal payload lists that no results bucket accounts for, in payload order."""
    buckets = ("merged", "failed", "not_attempted", "in_flight")
    accounted = {entry["id"] for bucket in buckets for entry in results.get(bucket, [])}
    return [
        {"id": entry["id"], "kind": kind}
        for key, kind in (("people", "person"), ("faces", "face"))
        for entry in payload.get(key, [])
        if entry["id"] not in accounted
    ]


def interrupt_open_merges(config_dir: Path) -> int:
    """Mark every journal row that never got an outcome as interrupted; return how many there were.

    Each such row keeps its `in_flight` chunk, which may have reached Immich.
    It gains an `unsent` list of the payload's people and faces that were neither sent nor settled.
    A missing state.db has nothing to sweep and is left uncreated.
    """
    if not (config_dir / "state.db").exists():
        return 0
    with closing(open_state(config_dir)) as conn, conn:
        open_rows = conn.execute(
            "SELECT id, payload_json, results_json FROM merge_journal WHERE outcome IS NULL"
        ).fetchall()
        finished = now()
        for journal_id, payload_json, results_json in open_rows:
            results: dict[str, Any] = json.loads(results_json)
            results["unsent"] = _unsent_ids(json.loads(payload_json), results)
            conn.execute(
                "UPDATE merge_journal SET outcome = 'interrupted', finished_at = ?, results_json = ? WHERE id = ?",
                (finished, json.dumps(results), journal_id),
            )
        return len(open_rows)


_MERGE_COLUMNS = "id, created_at, finished_at, anchor_person_id, mode, outcome, results_json"


def _merge_row(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "journal_id": row[0],
        "created_at": row[1],
        "finished_at": row[2],
        "anchor_id": row[3],
        "mode": row[4],
        "outcome": row[5],
        "results": json.loads(row[6]),
    }


def list_merges(config_dir: Path, limit: int = 50) -> list[dict[str, Any]]:
    """Return the newest journal rows without their payload, newest first."""
    with closing(open_state(config_dir)) as conn:
        rows = conn.execute(
            f"SELECT {_MERGE_COLUMNS} FROM merge_journal ORDER BY id DESC LIMIT ?",
            (limit,),
        ).fetchall()
    return [_merge_row(row) for row in rows]


def get_merge(config_dir: Path, journal_id: int) -> dict[str, Any] | None:
    """Return one journal row without its payload, or None."""
    with closing(open_state(config_dir)) as conn:
        row = conn.execute(f"SELECT {_MERGE_COLUMNS} FROM merge_journal WHERE id = ?", (journal_id,)).fetchone()
    return None if row is None else _merge_row(row)


def person_summary(person_id: str, name: str | None, feature_face_id: str | None) -> dict[str, Any]:
    """The name and feature face of one person in a run; a blank name is None."""
    return {"id": person_id, "name": name or None, "feature_face_id": feature_face_id}


def get_merge_people(config_dir: Path, journal_id: int) -> list[dict[str, Any]]:
    """Return the name and feature face id each person had when the run was confirmed, from the journal payload.

    An absent row, or a payload with no people list, answers an empty list.
    """
    with closing(open_state(config_dir)) as conn:
        row = conn.execute("SELECT payload_json FROM merge_journal WHERE id = ?", (journal_id,)).fetchone()
    if row is None:
        return []
    people: list[dict[str, Any]] = json.loads(row[0]).get("people", [])
    return [person_summary(person["id"], person["name"], person["feature_face_id"]) for person in people]
