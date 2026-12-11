"""SQLite state kept in the config directory."""

import json
import sqlite3
from collections.abc import Callable, Collection, Mapping
from contextlib import closing
from dataclasses import dataclass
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


MERGE_KIND = "merge"
"""The kind of a merge run, which migration 3 gives every row written before it."""


def start_merge(
    config_dir: Path,
    anchor_id: str | None,
    payload: dict[str, Any],
    mode: str,
    results: dict[str, Any],
    kind: str = MERGE_KIND,
) -> tuple[int, str]:
    """Insert a journal row of a run of the kind with no outcome and return its id and creation time.

    A run of a kind with no anchor gives None.
    """
    created = now()
    with closing(open_state(config_dir)) as conn, conn:
        cursor = conn.execute(
            "INSERT INTO merge_journal (created_at, anchor_person_id, payload_json, outcome, mode, results_json, kind) "
            "VALUES (?, ?, ?, NULL, ?, ?, ?)",
            (created, anchor_id, json.dumps(payload), mode, json.dumps(results), kind),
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


SweepHook = Callable[[sqlite3.Connection, int, dict[str, Any], dict[str, Any]], dict[str, Any]]
"""How the startup sweep closes an open row of one kind.

It is given the sweep's connection, the row's id, its payload, and its results, and answers the results to store.
It runs in the sweep's transaction, so it may close rows of its own kind's tables there too.
"""


def sweep_merge(
    _conn: sqlite3.Connection, _journal_id: int, payload: dict[str, Any], results: dict[str, Any]
) -> dict[str, Any]:
    """A merge row keeps its `in_flight` chunk, which may have reached Immich.

    It gains an `unsent` list of the payload's people and faces that were neither sent nor settled.
    """
    return {**results, "unsent": _unsent_ids(payload, results)}


def interrupt_open_merges(config_dir: Path, sweeps: Mapping[str, SweepHook] | None = None) -> int:
    """Mark every journal row of any kind that never got an outcome as interrupted; return how many there were.

    `sweeps` maps a kind to the hook that amends its rows' results, and None maps merge alone to `sweep_merge`.
    A row of a kind with no hook keeps its results as they are.
    A missing state.db has nothing to sweep and is left uncreated.
    """
    if not (config_dir / "state.db").exists():
        return 0
    hooks: Mapping[str, SweepHook] = {MERGE_KIND: sweep_merge} if sweeps is None else sweeps
    with closing(open_state(config_dir)) as conn, conn:
        open_rows = conn.execute(
            "SELECT id, kind, payload_json, results_json FROM merge_journal WHERE outcome IS NULL"
        ).fetchall()
        finished = now()
        for journal_id, kind, payload_json, results_json in open_rows:
            results: dict[str, Any] = json.loads(results_json)
            hook = hooks.get(kind)
            if hook is not None:
                results = hook(conn, journal_id, json.loads(payload_json), results)
            conn.execute(
                "UPDATE merge_journal SET outcome = 'interrupted', finished_at = ?, results_json = ? WHERE id = ?",
                (finished, json.dumps(results), journal_id),
            )
        return len(open_rows)


_MERGE_COLUMNS = "id, created_at, finished_at, anchor_person_id, mode, outcome, results_json, kind"


def _merge_row(row: tuple[Any, ...]) -> dict[str, Any]:
    return {
        "journal_id": row[0],
        "created_at": row[1],
        "finished_at": row[2],
        "anchor_id": row[3],
        "mode": row[4],
        "outcome": row[5],
        "results": json.loads(row[6]),
        "kind": row[7],
    }


def list_merges(config_dir: Path, limit: int = 50, kind: str = MERGE_KIND) -> list[dict[str, Any]]:
    """Return the newest journal rows of one kind without their payload, newest first."""
    with closing(open_state(config_dir)) as conn:
        rows = conn.execute(
            f"SELECT {_MERGE_COLUMNS} FROM merge_journal WHERE kind = ? ORDER BY id DESC LIMIT ?",
            (kind, limit),
        ).fetchall()
    return [_merge_row(row) for row in rows]


def get_merge(config_dir: Path, journal_id: int) -> dict[str, Any] | None:
    """Return one journal row of any kind without its payload, or None."""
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


LANDED_OUTCOMES = ("verified", "unknown", "interrupted")


@dataclass(frozen=True)
class Suspect:
    """One stored row of the Orientation tab's queue."""

    asset_id: str
    source: str
    pair_asset_id: str | None
    proposed_turn: int | None
    confidence: float | None
    status: str
    created_at: str
    updated_at: str


@dataclass(frozen=True)
class Proposal:
    """What a source would add for one asset: its source, and an optional pair link, turn, and confidence."""

    asset_id: str
    source: str
    pair_asset_id: str | None = None
    proposed_turn: int | None = None
    confidence: float | None = None


@dataclass(frozen=True)
class ChangeMark:
    """The edit change journal as a source saw it before its first read.

    `last_id` is the newest change's id, 0 for none.
    `in_flight` holds each asset with a change still `sent`, whose write may land at any moment.
    """

    last_id: int
    in_flight: frozenset[str]


@dataclass
class AddCounts:
    """What a source did to the queue: rows added, rows changed, and rows it left as they were."""

    added: int = 0
    updated: int = 0
    kept: int = 0


_SUSPECT_COLUMNS = "asset_id, source, pair_asset_id, proposed_turn, confidence, status, created_at, updated_at"


def suspects(config_dir: Path) -> list[Suspect]:
    """Every row of the queue, oldest first."""
    with closing(open_state(config_dir)) as conn:
        rows = conn.execute(
            f"SELECT {_SUSPECT_COLUMNS} FROM orientation_suspects ORDER BY created_at, asset_id"
        ).fetchall()
    return [Suspect(*row) for row in rows]


def is_queued(config_dir: Path, asset_id: str) -> bool:
    """Whether the queue holds a row for the asset, whatever its status."""
    with closing(open_state(config_dir)) as conn:
        row = conn.execute("SELECT 1 FROM orientation_suspects WHERE asset_id = ?", (asset_id,)).fetchone()
    return row is not None


def change_mark(config_dir: Path) -> ChangeMark:
    """The edit change journal's mark, taken before a source or a status change reads anything.

    Both reads run in one read transaction, so a change that finishes between them cannot slip past the mark.
    """
    with closing(open_state(config_dir)) as conn:
        conn.isolation_level = None
        conn.execute("BEGIN")
        last = conn.execute("SELECT coalesce(max(id), 0) FROM asset_edit_changes").fetchone()
        sent = conn.execute("SELECT DISTINCT asset_id FROM asset_edit_changes WHERE outcome = 'sent'").fetchall()
        conn.execute("COMMIT")
    return ChangeMark(int(last[0]), frozenset(str(row[0]) for row in sent))


def landed_applies(config_dir: Path) -> dict[str, list[tuple[int, list[dict[str, Any]]]]]:
    """Each asset's landed applies, newest first, as the change id and the after list it journaled.

    A change has landed where its outcome is one of `LANDED_OUTCOMES`, since each may have reached Immich.

    An apply is a change that undoes none, so its `undo_of` is null, and an undo names the change it undoes there.
    The after list is the edit list the apply wrote, in Immich's sequence order, each edit with its action and
    parameters.
    So `fingerprint.edits_fingerprint` reads it as it reads the database's edits.
    """
    placeholders = ", ".join("?" for _ in LANDED_OUTCOMES)
    with closing(open_state(config_dir)) as conn:
        rows = conn.execute(
            "SELECT id, asset_id, after_json FROM asset_edit_changes "
            f"WHERE undo_of IS NULL AND outcome IN ({placeholders}) ORDER BY id DESC",
            LANDED_OUTCOMES,
        ).fetchall()
    applies: dict[str, list[tuple[int, list[dict[str, Any]]]]] = {}
    for change_id, asset_id, after_json in rows:
        applies.setdefault(str(asset_id), []).append((int(change_id), json.loads(after_json)))
    return applies


def _changed_since(conn: sqlite3.Connection, mark: ChangeMark) -> set[str]:
    """The assets a change journaled after the mark is for, or one in flight at the mark, a dry run's aside."""
    rows = conn.execute(
        "SELECT DISTINCT asset_id FROM asset_edit_changes WHERE id > ? AND coalesce(outcome, '') <> 'simulated'",
        (mark.last_id,),
    ).fetchall()
    return {str(row[0]) for row in rows} | mark.in_flight


def _begin(conn: sqlite3.Connection) -> None:
    """Start a write transaction at once, so no apply can journal a change between its reads and its writes."""
    conn.isolation_level = None
    conn.execute("BEGIN IMMEDIATE")


def add_suspects(config_dir: Path, proposals: list[Proposal], fixed: set[str], mark: ChangeMark) -> AddCounts:
    """Add a source's proposals to the queue, in one transaction, by the queue's rules (section 14, Suspects).

    A row that is `dismissed` is kept as it is, and so is one whose asset is in `fixed`.
    So is one whose asset a change journaled since `mark` is for.
    That closes the gap between the source's read of the asset's edits and this write.
    A `pending` row takes a proposed turn and its confidence only where it has none, and with them the proposal's
    source.
    So a row's confidence always comes from its own source.
    A proposal's pair link replaces the row's.
    """
    counts = AddCounts()
    stamp = now()
    with closing(open_state(config_dir)) as conn:
        _begin(conn)
        try:
            blocked = fixed | _changed_since(conn, mark)
            for proposal in proposals:
                outcome = _add_one(conn, proposal, blocked, stamp)
                if outcome == "added":
                    counts.added += 1
                elif outcome == "updated":
                    counts.updated += 1
                else:
                    counts.kept += 1
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return counts


def _add_one(conn: sqlite3.Connection, proposal: Proposal, blocked: set[str], stamp: str) -> str:
    """Apply one proposal and say whether its row was added, updated, or kept."""
    if proposal.asset_id in blocked:
        return "kept"
    row = conn.execute(
        f"SELECT {_SUSPECT_COLUMNS} FROM orientation_suspects WHERE asset_id = ?", (proposal.asset_id,)
    ).fetchone()
    if row is None:
        conn.execute(
            f"INSERT INTO orientation_suspects ({_SUSPECT_COLUMNS}) VALUES (?, ?, ?, ?, ?, 'pending', ?, ?)",
            (
                proposal.asset_id,
                proposal.source,
                proposal.pair_asset_id,
                proposal.proposed_turn,
                proposal.confidence,
                stamp,
                stamp,
            ),
        )
        return "added"
    current = Suspect(*row)
    if current.status != "pending":
        return "kept"
    source, turn, confidence = current.source, current.proposed_turn, current.confidence
    if turn is None and proposal.proposed_turn is not None:
        source, turn, confidence = proposal.source, proposal.proposed_turn, proposal.confidence
    pair = current.pair_asset_id if proposal.pair_asset_id is None else proposal.pair_asset_id
    if (source, turn, confidence, pair) == (
        current.source,
        current.proposed_turn,
        current.confidence,
        current.pair_asset_id,
    ):
        return "kept"
    conn.execute(
        "UPDATE orientation_suspects SET source = ?, proposed_turn = ?, confidence = ?, pair_asset_id = ?, "
        "updated_at = ? WHERE asset_id = ?",
        (source, turn, confidence, pair, stamp, proposal.asset_id),
    )
    return "updated"


def flag_suspect(config_dir: Path, asset_id: str, source: str) -> bool:
    """Put a workbench flag on the queue and return whether it added the row.

    A new row has no proposal. An existing row returns to `pending` and loses its proposal, keeping its source.
    A flag is the user's own request, so it changes a dismissed row too, and a fix is read live, so it stays one.
    """
    stamp = now()
    with closing(open_state(config_dir)) as conn, conn:
        cursor = conn.execute(
            "UPDATE orientation_suspects SET status = 'pending', proposed_turn = NULL, confidence = NULL, "
            "updated_at = ? WHERE asset_id = ?",
            (stamp, asset_id),
        )
        if cursor.rowcount:
            return False
        conn.execute(
            f"INSERT INTO orientation_suspects ({_SUSPECT_COLUMNS}) VALUES (?, ?, NULL, NULL, NULL, 'pending', ?, ?)",
            (asset_id, source, stamp, stamp),
        )
        return True


def set_suspect_status(
    config_dir: Path,
    asset_ids: list[str],
    status: str,
    blocked: set[str],
    partners: Mapping[str, Collection[str]],
    mark: ChangeMark,
) -> list[str]:
    """Set the stored status of each queued asset, in one transaction, and return those it changed, in order.

    An asset in `blocked` is left as it is.
    So is one that a change journaled since `mark` is for, or one of its `partners`, since its status may be read
    before that change.
    """
    changed: list[str] = []
    stamp = now()
    with closing(open_state(config_dir)) as conn:
        _begin(conn)
        try:
            moved = _changed_since(conn, mark)
            for asset_id in asset_ids:
                if asset_id in blocked or asset_id in moved or not moved.isdisjoint(partners.get(asset_id, ())):
                    continue
                cursor = conn.execute(
                    "UPDATE orientation_suspects SET status = ?, updated_at = ? WHERE asset_id = ? AND status <> ?",
                    (status, stamp, asset_id, status),
                )
                if cursor.rowcount:
                    changed.append(asset_id)
            conn.execute("COMMIT")
        except BaseException:
            conn.execute("ROLLBACK")
            raise
    return changed
