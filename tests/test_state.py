from pathlib import Path

from immich_people_merge.state import MIGRATIONS, open_state


def test_migration_is_idempotent(tmp_path: Path) -> None:
    open_state(tmp_path).close()
    conn = open_state(tmp_path)
    versions = [row[0] for row in conn.execute("SELECT version FROM schema_version")]
    tables = {row[0] for row in conn.execute("SELECT name FROM sqlite_master WHERE type = 'table'")}
    conn.close()
    assert versions == list(range(1, len(MIGRATIONS) + 1))
    assert {"merge_journal", "immich_config_changes", "settings_audit"} <= tables
