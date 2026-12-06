import pytest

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


def test_counts_from_a_complete_schema(monkeypatch: pytest.MonkeyPatch) -> None:
    import psycopg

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
        def __enter__(self) -> FakeConnection:
            return self

        def __exit__(self, *_args: object) -> None:
            return None

        def cursor(self) -> FakeCursor:
            return FakeCursor()

    monkeypatch.setattr(psycopg, "connect", lambda *_a, **_k: FakeConnection())  # pyright: ignore[reportUnknownLambdaType]
    status = check_database("postgresql://example.invalid/db")
    assert status.reachable
    assert status.schema_ok
    assert status.counts == {"faces": 7, "people": 7, "named_people": 7, "loose_faces": 7}
