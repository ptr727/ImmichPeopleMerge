"""SQLite state kept in the config directory."""

import json
import sqlite3
from contextlib import closing
from datetime import UTC, datetime
from pathlib import Path
from typing import Any, cast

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


def start_merge(
    config_dir: Path, anchor_id: str, payload: dict[str, Any], mode: str, results: dict[str, Any]
) -> tuple[int, str]:
    """Insert a merge journal row with no outcome and return its id and creation time."""
    created = _now()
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
    finished = _now()
    with closing(open_state(config_dir)) as conn, conn:
        conn.execute(
            "UPDATE merge_journal SET outcome = ?, finished_at = ?, results_json = ? WHERE id = ?",
            (outcome, finished, json.dumps(results), journal_id),
        )
    return finished


def _unsent_ids(payload_json: str | None, results: dict[str, Any]) -> list[dict[str, str]]:
    """The people and faces the journal payload lists that no results bucket accounts for, in payload order."""
    try:
        payload: Any = json.loads(payload_json) if payload_json else {}
    except ValueError:
        return []
    if not isinstance(payload, dict):
        return []
    accounted: set[str] = set()
    for bucket in ("merged", "failed", "not_attempted", "in_flight"):
        for entry in results.get(bucket) or []:
            if isinstance(entry, dict) and "id" in entry:
                accounted.add(str(cast("dict[str, Any]", entry)["id"]))
    unsent: list[dict[str, str]] = []
    for key, kind in (("people", "person"), ("faces", "face")):
        listed: Any = cast("dict[str, Any]", payload).get(key)
        for entry in listed if isinstance(listed, list) else []:  # pyright: ignore[reportUnknownVariableType]
            item_id: Any = cast("dict[str, Any]", entry).get("id") if isinstance(entry, dict) else None
            if isinstance(item_id, str) and item_id not in accounted:
                unsent.append({"id": item_id, "kind": kind})
    return unsent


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
        now = _now()
        for journal_id, payload_json, results_json in open_rows:
            try:
                loaded: Any = json.loads(results_json) if results_json else {}
            except ValueError:
                loaded = {}
            results: dict[str, Any] = cast("dict[str, Any]", loaded) if isinstance(loaded, dict) else {}
            results.setdefault("in_flight", [])
            results["unsent"] = _unsent_ids(payload_json, results)
            conn.execute(
                "UPDATE merge_journal SET outcome = 'interrupted', finished_at = ?, results_json = ? WHERE id = ?",
                (now, json.dumps(results), journal_id),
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
        "results": json.loads(row[6]) if row[6] else {},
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


def get_merge_people(config_dir: Path, journal_id: int) -> list[dict[str, Any]]:
    """Return the name and feature face id each person had when the run was confirmed, from the journal payload.

    An absent row, a payload that is not JSON, or a payload with no people list answers an empty list.
    """
    with closing(open_state(config_dir)) as conn:
        row = conn.execute("SELECT payload_json FROM merge_journal WHERE id = ?", (journal_id,)).fetchone()
    if row is None or not row[0]:
        return []
    try:
        payload: Any = json.loads(row[0])
    except ValueError:
        return []
    listed: Any = cast("dict[str, Any]", payload).get("people") if isinstance(payload, dict) else None
    if not isinstance(listed, list):
        return []
    found: list[dict[str, Any]] = []
    for entry in listed:  # pyright: ignore[reportUnknownVariableType]
        if not isinstance(entry, dict):
            continue
        item = cast("dict[str, Any]", entry)
        if isinstance(item.get("id"), str):
            found.append(
                {"id": item["id"], "name": item.get("name") or None, "feature_face_id": item.get("feature_face_id")}
            )
    return found
