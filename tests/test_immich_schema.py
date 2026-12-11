import re

import psycopg
import pytest

from immich_people_merge import immich_schema
from immich_people_merge.immich_schema import REQUIRED, check_database, find_missing


def full_listing() -> list[tuple[str, str]]:
    return [(table, column) for table, columns in REQUIRED.items() for column in columns]


def test_all_present() -> None:
    assert find_missing(full_listing()) == []


def test_missing_column_and_table_named() -> None:
    listing = [pair for pair in full_listing() if pair != ("asset_face", "personGroupId") and pair[0] != "asset"]
    assert find_missing(listing) == ["asset_face.personGroupId", "asset"]


def test_no_database_url() -> None:
    status = check_database(None)
    assert not status.reachable
    assert status.error


def test_unreachable_database() -> None:
    status = check_database("postgresql://nobody@127.0.0.1:1/none?connect_timeout=1")
    assert not status.reachable
    assert status.error is not None
    assert "OperationalError" in status.error


def test_person_has_no_id_column() -> None:
    assert "id" not in REQUIRED["person"]
    assert "personGroupId" in REQUIRED["person"]


@pytest.mark.parametrize("table", list(REQUIRED))
def test_each_table_checked(table: str) -> None:
    assert find_missing(pair for pair in full_listing() if pair[0] != table) == [table]


def test_counts_from_a_complete_schema_over_a_read_only_session(monkeypatch: pytest.MonkeyPatch) -> None:
    class FakeCursor:
        def __init__(self) -> None:
            self.last = ""

        def __enter__(self) -> FakeCursor:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, sql: str, _params: object = None) -> None:
            self.last = sql

        def fetchall(self) -> list[tuple[str, str]]:
            return full_listing()

        def fetchone(self) -> tuple[int]:
            return (7,)

    class FakeConnection:
        def __init__(self) -> None:
            self.read_only = False
            self.isolation_level: psycopg.IsolationLevel | None = None
            self.executed: list[str] = []

        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def execute(self, sql: str) -> None:
            self.executed.append(sql)

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    conn = FakeConnection()
    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_k: conn)  # pyright: ignore[reportUnknownLambdaType]
    status = check_database("postgresql://example.invalid/db")
    assert conn.read_only
    assert conn.isolation_level == psycopg.IsolationLevel.REPEATABLE_READ
    assert conn.executed == ["SET TIME ZONE 'UTC'"]
    assert status.reachable
    assert status.schema_ok
    assert status.counts == {"faces": 7, "people": 7, "named_people": 7, "loose_faces": 7}


def queries() -> dict[str, str]:
    """Every query the tool runs on Immich's tables, by name, the column listing of the check itself aside."""
    found = {
        name: value
        for name, value in vars(immich_schema).items()
        if name.endswith("_SQL") and name != "COLUMNS_SQL" and isinstance(value, str)
    }
    found.update({f"COUNTS_SQL[{name}]": sql for name, sql in immich_schema.COUNTS_SQL.items()})
    return found


def read_columns(query: str) -> set[tuple[str, str]]:
    """The (table, column) pairs one query reads.

    A qualified reference names its table. In a query on one table, a quoted identifier is a column of it.
    So is a bare word naming one of its required columns.
    """
    tables = set(re.findall(r"\b(?:FROM|JOIN) (\w+)", query))
    pairs = {(table, column) for table, column in re.findall(r'\b(\w+)\."?(\w+)"?', query) if table in tables}
    if len(tables) == 1:
        (table,) = tables
        pairs |= {(table, column) for column in re.findall(r'"(\w+)"', query)}
        pairs |= {(table, word) for word in re.findall(r"\b(\w+)\b", query) if word in REQUIRED.get(table, [])}
    return pairs


def test_the_queries_are_collected() -> None:
    assert {"ROTATE_EDITS_SQL", "PEOPLE_SQL", "FACES_COPY_SQL", "COUNTS_SQL[faces]"} <= set(queries())


def test_required_is_exactly_what_the_queries_read() -> None:
    read = set().union(*(read_columns(query) for query in queries().values()))
    required = {(table, column) for table, columns in REQUIRED.items() for column in columns}
    assert sorted(read - required) == []
    assert sorted(required - read) == []
