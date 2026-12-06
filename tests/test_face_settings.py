import sqlite3
from pathlib import Path
from typing import Any

import pytest
from fastapi.testclient import TestClient
from stub_immich import DEFAULT_CONFIG, KeyRecord, StubImmich, face_queues

from immich_people_merge.api import Dependencies, create_app
from immich_people_merge.config import Environment, Settings, SettingsStore, write_settings
from immich_people_merge.face_settings import (
    SPEC_BY_KEY,
    SPECS,
    WriteRefused,
    coerce,
    diff,
    flatten,
    with_value,
)
from immich_people_merge.immich_client import ImmichClient, has_permission
from immich_people_merge.immich_schema import DatabaseStatus
from immich_people_merge.state import config_changes

ADMIN = ["adminConfig.read", "adminConfig.update", "queue.read"]
USER = ["userPreference.read", "userPreference.update", "person.read"]
MAX_DISTANCE = "machineLearning.facialRecognition.maxDistance"


def make_stub(version: tuple[int, int, int] = (3, 4, 2), admin: list[str] | None = None) -> StubImmich:
    stub = StubImmich(version=version, queues=face_queues())
    stub.keys["admin-key"] = KeyRecord(ADMIN if admin is None else admin)
    stub.keys["user-key"] = KeyRecord(USER, admin=False)
    return stub


def make_app(tmp_path: Path, stub: StubImmich, writes: bool = True, **env: Any) -> tuple[TestClient, Path]:
    values: dict[str, Any] = {
        "immich_url": "http://immich-server.example.invalid:2283",
        "immich_external_url": "https://photos.example.invalid",
        "api_key": "user-key",
        "admin_api_key": "admin-key",
        "database_url": None,
        "config_dir": tmp_path / "cfg",
        "cache_dir": tmp_path / "cache",
        "port": 8080,
        "static_dir": tmp_path / "static",
    }
    values.update(env)
    environment = Environment(**values)
    store = SettingsStore(environment.config_dir)
    write_settings(store.path, Settings(allow_immich_config_writes=writes))
    transport = stub.transport()

    def factory(url: str, key: str | None) -> ImmichClient:
        return ImmichClient(url, key, transport=transport)

    ok = DatabaseStatus(reachable=True, schema_ok=True)
    deps = Dependencies(env=environment, settings=store, client_factory=factory, database_check=lambda _url: ok)
    return TestClient(create_app(deps)), environment.config_dir


def setting(document: dict[str, Any], key: str) -> dict[str, Any]:
    return next(item for item in document["settings"] if item["key"] == key)


def journal(config_dir: Path) -> list[tuple[str, str]]:
    return [(row["path"], row["outcome"]) for row in reversed(config_changes(config_dir))]


def test_every_covered_setting_is_described() -> None:
    assert [spec.key for spec in SPECS] == [
        "machineLearning.enabled",
        "machineLearning.facialRecognition.enabled",
        "machineLearning.facialRecognition.modelName",
        "machineLearning.facialRecognition.minScore",
        MAX_DISTANCE,
        "machineLearning.facialRecognition.minFaces",
        "people.enabled",
        "people.minimumFaces",
    ]
    for spec in SPECS:
        assert spec.meaning and spec.effect and spec.follow_up
        assert ".".join(spec.path) == spec.key


def test_document_on_3_4_2(tmp_path: Path) -> None:
    stub = make_stub()
    stub.config["machineLearning"]["facialRecognition"]["maxDistance"] = 0.3
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    assert body["errors"] == []
    assert body["sources_known"] is False
    assert body["config_file"] is False
    row = setting(body, MAX_DISTANCE)
    assert (row["value"], row["default"], row["source"]) == (0.3, 0.5, "unknown")
    assert row["writable"] is True
    prefs = setting(body, "people.minimumFaces")
    assert (prefs["value"], prefs["default"], prefs["source"]) == (3, 3, "user preference")
    assert body["queues"] == [
        {"name": "faceDetection", "active": 0, "waiting": 0, "paused": False, "running": False},
        {"name": "facialRecognition", "active": 0, "waiting": 0, "paused": False, "running": False},
    ]
    assert body["recognition_running"] is False
    assert body["links"]["queues"] == "https://photos.example.invalid/admin/queues"
    assert "admin-key" not in str(body)


def test_document_on_4_0_reports_sources_and_locks(tmp_path: Path) -> None:
    stub = make_stub((4, 0, 0))
    stub.config["machineLearning"]["facialRecognition"]["minFaces"] = 2
    stub.locked = {"machineLearning.facialRecognition.minScore"}
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    assert body["sources_known"] is True
    assert setting(body, "machineLearning.facialRecognition.minFaces")["source"] == "database"
    assert setting(body, MAX_DISTANCE)["source"] == "default"
    locked = setting(body, "machineLearning.facialRecognition.minScore")
    assert locked["source"] == "file"
    assert locked["writable"] is False
    assert "config file" in locked["write_block"]


def test_config_file_on_3_4_2_blocks_admin_writes(tmp_path: Path) -> None:
    stub = make_stub()
    stub.config_file = True
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    row = setting(body, MAX_DISTANCE)
    assert row["source"] == "file"
    assert "config file" in row["write_block"]
    assert setting(body, "people.minimumFaces")["writable"] is True


def test_running_queue_is_flagged(tmp_path: Path) -> None:
    stub = make_stub()
    stub.queues = face_queues(recognition_waiting=40)
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    assert body["recognition_running"] is True


def test_gates_report_their_reason(tmp_path: Path) -> None:
    read_only = make_stub(admin=["adminConfig.read"])
    body = make_app(tmp_path, read_only)[0].get("/api/face-settings").json()
    assert setting(body, MAX_DISTANCE)["write_block"] == "The admin key lacks adminConfig.update."
    assert "queue.read" in body["errors"][0]
    toggled_off = make_app(tmp_path / "off", make_stub(), writes=False)[0].get("/api/face-settings").json()
    assert "turned off" in setting(toggled_off, MAX_DISTANCE)["write_block"]
    assert "turned off" in setting(toggled_off, "people.enabled")["write_block"]
    no_prefs = make_stub()
    no_prefs.keys["user-key"] = KeyRecord(["userPreference.read"], admin=False)
    body = make_app(tmp_path / "prefs", no_prefs)[0].get("/api/face-settings").json()
    assert "userPreference.update" in setting(body, "people.enabled")["write_block"]


def test_full_access_key_reads_all() -> None:
    assert has_permission(["all"], "adminConfig.update")
    assert has_permission(["person.merge"], "person.merge")
    assert not has_permission(["person.read"], "person.merge")
    assert not has_permission(None, "person.read")


def test_missing_keys_and_url_are_reported(tmp_path: Path) -> None:
    body = make_app(tmp_path, make_stub(), admin_api_key=None)[0].get("/api/face-settings").json()
    assert "No admin API key" in body["errors"][0]
    assert setting(body, MAX_DISTANCE)["readable"] is False
    assert setting(body, "people.enabled")["value"] is True
    body = make_app(tmp_path / "u", make_stub(), immich_url=None, immich_external_url=None)[0]
    document = body.get("/api/face-settings").json()
    assert document["errors"][0] == "IMMICH_URL is not set"
    assert document["links"] is None


def test_unreachable_immich_is_reported(tmp_path: Path) -> None:
    stub = make_stub()
    stub.unreachable = True
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    assert any("unreachable" in error for error in body["errors"])
    assert body["queues"] is None
    assert all(item["writable"] is False for item in body["settings"])


def test_preview_shows_one_change(tmp_path: Path) -> None:
    client = make_app(tmp_path, make_stub())[0]
    response = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35})
    assert response.status_code == 200
    body = response.json()
    assert body["changes"] == [{"path": MAX_DISTANCE, "before": 0.5, "after": 0.35}]
    assert len(body["fingerprint"]) == 64


@pytest.mark.parametrize(
    ("key", "value", "status"),
    [
        (MAX_DISTANCE, 0.5, 409),
        (MAX_DISTANCE, 5, 422),
        (MAX_DISTANCE, "far", 422),
        ("machineLearning.facialRecognition.minFaces", 1.5, 422),
        ("machineLearning.facialRecognition.minFaces", 0, 422),
        ("machineLearning.enabled", 1, 422),
        ("machineLearning.facialRecognition.modelName", " ", 422),
        ("machineLearning.clip.enabled", False, 404),
    ],
)
def test_preview_refusals(tmp_path: Path, key: str, value: object, status: int) -> None:
    client = make_app(tmp_path, make_stub())[0]
    assert client.post("/api/face-settings/preview", json={"key": key, "value": value}).status_code == status


def test_apply_writes_verifies_and_journals(tmp_path: Path) -> None:
    stub = make_stub()
    client, config_dir = make_app(tmp_path, stub)
    preview = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).json()
    response = client.post(
        "/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.35, "fingerprint": preview["fingerprint"]}
    )
    assert response.status_code == 200
    assert response.json()["after"] == 0.35
    assert "Missing" in response.json()["follow_up"]
    assert stub.config["machineLearning"]["facialRecognition"]["maxDistance"] == 0.35
    # Every other field went back unchanged in the full-object PUT.
    rest = {k: v for k, v in flatten(stub.config).items() if k != MAX_DISTANCE}
    assert rest == {k: v for k, v in flatten(DEFAULT_CONFIG).items() if k != MAX_DISTANCE}
    assert journal(config_dir) == [(MAX_DISTANCE, "verified")]
    changes = client.get("/api/face-settings/changes").json()
    assert changes[0]["before"] == 0.5
    assert changes[0]["after"] == 0.35


def test_apply_user_preference(tmp_path: Path) -> None:
    stub = make_stub()
    client, config_dir = make_app(tmp_path, stub)
    key = "people.minimumFaces"
    preview = client.post("/api/face-settings/preview", json={"key": key, "value": 1}).json()
    response = client.post(
        "/api/face-settings/apply", json={"key": key, "value": 1, "fingerprint": preview["fingerprint"]}
    )
    assert response.status_code == 200
    assert stub.keys["user-key"].preferences["people"]["minimumFaces"] == 1
    put = next(request for request in stub.requests if request.method == "PUT")
    assert put.content == b'{"people":{"minimumFaces":1}}'
    assert journal(config_dir) == [(key, "verified")]


def test_apply_refuses_a_change_since_the_preview(tmp_path: Path) -> None:
    stub = make_stub()
    client, config_dir = make_app(tmp_path, stub)
    preview = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).json()
    stub.config["machineLearning"]["facialRecognition"]["minFaces"] = 4
    response = client.post(
        "/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.35, "fingerprint": preview["fingerprint"]}
    )
    assert response.status_code == 409
    assert "changed since the preview" in response.json()["detail"]
    assert journal(config_dir) == []
    assert stub.config["machineLearning"]["facialRecognition"]["maxDistance"] == 0.5


def test_apply_needs_a_fingerprint(tmp_path: Path) -> None:
    client = make_app(tmp_path, make_stub())[0]
    assert client.post("/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.35}).status_code == 422


def test_apply_reports_an_unexpected_reread(tmp_path: Path) -> None:
    stub = make_stub()
    stub.drift_on_put = ("machineLearning.facialRecognition.minFaces", 9)
    client, config_dir = make_app(tmp_path, stub)
    preview = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).json()
    response = client.post(
        "/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.35, "fingerprint": preview["fingerprint"]}
    )
    assert response.status_code == 502
    [(path, outcome)] = journal(config_dir)
    assert path == MAX_DISTANCE
    assert outcome.startswith("mismatch:")
    assert "minFaces" in outcome


def test_apply_reports_a_refusal(tmp_path: Path) -> None:
    stub = make_stub()
    client, config_dir = make_app(tmp_path, stub)
    preview = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).json()
    stub.refuse_put = "Validation failed"
    response = client.post(
        "/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.35, "fingerprint": preview["fingerprint"]}
    )
    assert response.status_code == 502
    assert "Validation failed" in response.json()["detail"]
    [(_path, outcome)] = journal(config_dir)
    assert outcome.startswith("refused:")


def test_gates_are_rechecked_at_write_time(tmp_path: Path) -> None:
    stub = make_stub((4, 0, 0))
    stub.locked = {MAX_DISTANCE}
    client = make_app(tmp_path, stub)[0]
    response = client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35})
    assert response.status_code == 409
    assert "config file" in response.json()["detail"]
    off = make_app(tmp_path / "off", make_stub(), writes=False)[0]
    assert off.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).status_code == 409


def test_unconfigured_key_and_unreachable_write(tmp_path: Path) -> None:
    client = make_app(tmp_path, make_stub(), admin_api_key=None)[0]
    assert client.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35}).status_code == 409
    stub = make_stub()
    stub.unreachable = True
    down = make_app(tmp_path / "down", stub)[0]
    response = down.post("/api/face-settings/preview", json={"key": MAX_DISTANCE, "value": 0.35})
    assert response.status_code == 502


def test_tool_settings_update_is_audited(tmp_path: Path) -> None:
    client, config_dir = make_app(tmp_path, make_stub(), writes=False)
    response = client.put("/api/settings", json={"allow_immich_config_writes": True, "schema_version": 7})
    assert response.status_code == 200
    assert response.json()["allow_immich_config_writes"] is True
    assert response.json()["schema_version"] == 1
    assert client.put("/api/settings", json={"merge_chunk_size": 0}).status_code == 422
    assert client.put("/api/settings", json={"unknown": 1}).status_code == 422
    assert client.put("/api/settings", json={"allow_immich_config_writes": True}).status_code == 200
    conn = sqlite3.connect(config_dir / "state.db")
    try:
        rows = conn.execute("SELECT before_json, after_json FROM settings_audit").fetchall()
    finally:
        conn.close()
    assert len(rows) == 1
    assert '"allow_immich_config_writes": false' in rows[0][0]


def test_helpers() -> None:
    assert flatten({"a": {"b": 1, "c": []}, "d": {}}) == {"a.b": 1, "a.c": [], "d": {}}
    assert diff({"a": {"b": 1}}, {"a": {"b": 2, "c": 3}}) == [
        {"path": "a.b", "before": 1, "after": 2},
        {"path": "a.c", "before": None, "after": 3},
    ]
    with pytest.raises(WriteRefused):
        with_value({"a": 1}, ("a", "b"), 2)
    assert coerce(SPEC_BY_KEY["machineLearning.facialRecognition.minFaces"], 2.0) == 2
    assert coerce(SPEC_BY_KEY["machineLearning.facialRecognition.modelName"], " antelopev2 ") == "antelopev2"
    with pytest.raises(WriteRefused):
        coerce(SPEC_BY_KEY[MAX_DISTANCE], float("nan"))
    with pytest.raises(WriteRefused):
        coerce(SPEC_BY_KEY[MAX_DISTANCE], 0.05)


def test_lookup_admin_lock_and_source_edges(tmp_path: Path) -> None:
    from immich_people_merge.face_settings import admin_lock, lookup

    assert lookup({"a": 1}, ("a", "b")) is None
    assert coerce(SPEC_BY_KEY["machineLearning.enabled"], False) is False
    assert admin_lock([], None, MAX_DISTANCE) == "Immich did not report this field's source."
    assert admin_lock(None, None, MAX_DISTANCE) == "Immich did not say whether a config file is in use."
    stub = make_stub((4, 0, 0))
    del stub.config["machineLearning"]["facialRecognition"]["maxDistance"]
    body = make_app(tmp_path, stub)[0].get("/api/face-settings").json()
    row = setting(body, MAX_DISTANCE)
    assert (row["source"], row["writable"]) == ("unknown", False)


def test_apply_refuses_the_current_value(tmp_path: Path) -> None:
    from immich_people_merge.face_settings import fingerprint

    stub = make_stub()
    client = make_app(tmp_path, stub)[0]
    response = client.post(
        "/api/face-settings/apply", json={"key": MAX_DISTANCE, "value": 0.5, "fingerprint": fingerprint(stub.config)}
    )
    assert response.status_code == 409


def test_default_client_is_the_real_one() -> None:
    from immich_people_merge.api import _default_client  # pyright: ignore[reportPrivateUsage]

    client = _default_client("http://immich-server.example.invalid:2283", None)
    assert isinstance(client, ImmichClient)
    client.close()
