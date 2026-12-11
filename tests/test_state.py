import sqlite3
from contextlib import closing
from pathlib import Path

import pytest

from immich_people_merge.state import (
    MIGRATIONS,
    finish_merge,
    get_merge,
    interrupt_open_merges,
    list_merges,
    open_state,
    save_merge_results,
    start_merge,
)


def test_migration_is_idempotent(tmp_path: Path) -> None:
    open_state(tmp_path).close()
    conn = open_state(tmp_path)
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_version")]
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert versions == list(range(1, len(MIGRATIONS) + 1))
    assert {
        "merge_journal",
        "immich_config_changes",
        "settings_audit",
        "orientation_suspects",
        "asset_edit_changes",
        "immich_job_requests",
    } <= tables


def test_migration_two_adds_the_journal_columns(tmp_path: Path) -> None:
    conn = open_state(tmp_path)
    columns = [row[1] for row in conn.execute("PRAGMA table_info(merge_journal)")]
    conn.close()
    assert columns[:8] == [
        "id",
        "created_at",
        "anchor_person_id",
        "payload_json",
        "outcome",
        "mode",
        "finished_at",
        "results_json",
    ]


def test_migration_two_upgrades_a_version_one_database(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "state.db")
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    conn.executescript(f"BEGIN;{MIGRATIONS[0]}INSERT INTO schema_version (version) VALUES (1);COMMIT;")
    conn.execute("INSERT INTO merge_journal (anchor_person_id, payload_json) VALUES ('a', '{}')")
    conn.commit()
    conn.close()
    with closing(open_state(tmp_path)) as upgraded:
        row = upgraded.execute(
            "SELECT anchor_person_id, payload_json, mode, finished_at, results_json FROM merge_journal"
        ).fetchone()
    assert row == ("a", "{}", None, None, None)


def test_journal_lifecycle(tmp_path: Path) -> None:
    journal_id, created = start_merge(tmp_path, "anchor", {"before": 1}, "live", {"done": 0})
    row = get_merge(tmp_path, journal_id)
    assert row is not None
    assert (row["outcome"], row["mode"], row["created_at"], row["results"]) == (None, "live", created, {"done": 0})
    save_merge_results(tmp_path, journal_id, {"done": 2})
    finished = finish_merge(tmp_path, journal_id, "completed", {"done": 3})
    row = get_merge(tmp_path, journal_id)
    assert row is not None
    assert (row["outcome"], row["finished_at"], row["results"]) == ("completed", finished, {"done": 3})
    assert "payload" not in row
    assert [item["journal_id"] for item in list_merges(tmp_path)] == [journal_id]


def test_interrupt_sweep_marks_only_open_rows(tmp_path: Path) -> None:
    open_id, _ = start_merge(tmp_path, "a", {}, "live", {})
    done_id, _ = start_merge(tmp_path, "b", {}, "dry_run", {})
    finish_merge(tmp_path, done_id, "simulated", {})
    assert interrupt_open_merges(tmp_path) == 1
    outcomes = {item["journal_id"]: item["outcome"] for item in list_merges(tmp_path)}
    assert outcomes == {open_id: "interrupted", done_id: "simulated"}
    assert interrupt_open_merges(tmp_path) == 0


def test_interrupt_sweep_lists_the_faces_and_people_never_sent(tmp_path: Path) -> None:
    payload = {"people": [{"id": "p1"}, {"id": "p2"}, {"id": "p3"}], "faces": [{"id": "f1"}, {"id": "f2"}]}
    results = {"merged": [{"id": "p1", "kind": "person"}], "in_flight": [{"id": "p2", "kind": "person"}]}
    journal_id, _ = start_merge(tmp_path, "a", payload, "live", results)
    assert interrupt_open_merges(tmp_path) == 1
    row = get_merge(tmp_path, journal_id)
    assert row is not None
    assert row["results"]["in_flight"] == [{"id": "p2", "kind": "person"}]
    assert row["results"]["unsent"] == [
        {"id": "p3", "kind": "person"},
        {"id": "f1", "kind": "face"},
        {"id": "f2", "kind": "face"},
    ]


def test_interrupt_sweep_leaves_a_missing_database_uncreated(tmp_path: Path) -> None:
    assert interrupt_open_merges(tmp_path / "none") == 0
    assert not (tmp_path / "none").exists()


def columns_of(conn: sqlite3.Connection, table: str) -> list[str]:
    return [row[1] for row in conn.execute(f"PRAGMA table_info({table})")]


def test_migration_three_adds_the_orientation_tables_and_the_run_kind(tmp_path: Path) -> None:
    with closing(open_state(tmp_path)) as conn:
        assert columns_of(conn, "merge_journal")[-1] == "kind"
        assert columns_of(conn, "orientation_suspects") == [
            "asset_id",
            "source",
            "pair_asset_id",
            "proposed_turn",
            "confidence",
            "status",
            "created_at",
            "updated_at",
        ]
        assert columns_of(conn, "asset_edit_changes") == [
            "id",
            "run_id",
            "created_at",
            "asset_id",
            "mode",
            "before_json",
            "after_json",
            "baseline_sha256",
            "ready_at",
            "face_ids_json",
            "outcome",
            "detail",
            "undo_of",
        ]
        assert columns_of(conn, "immich_job_requests") == [
            "id",
            "created_at",
            "name",
            "asset_ids_json",
            "mode",
            "immich_version",
            "outcome",
            "detail",
        ]


def test_migration_three_makes_every_existing_journal_row_a_merge(tmp_path: Path) -> None:
    conn = sqlite3.connect(tmp_path / "state.db")
    conn.execute("CREATE TABLE schema_version (version INTEGER NOT NULL)")
    for version, script in enumerate(MIGRATIONS[:2], start=1):
        conn.executescript(f"BEGIN;{script}INSERT INTO schema_version (version) VALUES ({version});COMMIT;")
    conn.execute("INSERT INTO merge_journal (anchor_person_id, payload_json, outcome) VALUES ('a', '{}', 'completed')")
    conn.execute("INSERT INTO merge_journal (anchor_person_id, payload_json) VALUES ('b', '{}')")
    conn.commit()
    conn.close()
    with closing(open_state(tmp_path)) as upgraded:
        rows = upgraded.execute("SELECT anchor_person_id, outcome, kind FROM merge_journal ORDER BY id").fetchall()
        versions = [row[0] for row in upgraded.execute("SELECT version FROM schema_version")]
    assert rows == [("a", "completed", "merge"), ("b", None, "merge")]
    assert versions == [1, 2, 3]


def test_a_merge_started_after_migration_three_is_a_merge(tmp_path: Path) -> None:
    journal_id, _ = start_merge(tmp_path, "anchor", {}, "live", {})
    with closing(open_state(tmp_path)) as conn:
        assert conn.execute("SELECT kind FROM merge_journal WHERE id = ?", (journal_id,)).fetchone() == ("merge",)


def test_the_suspect_queue_stores_only_a_pending_or_dismissed_status_and_a_quarter_turn(tmp_path: Path) -> None:
    insert = (
        "INSERT INTO orientation_suspects (asset_id, source, proposed_turn, status, created_at, updated_at) "
        "VALUES (?, 'flag', ?, ?, 't', 't')"
    )
    with closing(open_state(tmp_path)) as conn, conn:
        conn.execute(insert, ("a", 90, "pending"))
        conn.execute(insert, ("b", None, "dismissed"))
        for asset_id, turn, status in (("c", 90, "fixed"), ("d", 45, "pending"), ("e", 0, "pending")):
            with pytest.raises(sqlite3.IntegrityError):
                conn.execute(insert, (asset_id, turn, status))
