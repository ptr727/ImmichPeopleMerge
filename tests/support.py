"""Builders shared by the tests that run the app against a stub library."""

import signal
import socket
from pathlib import Path

from fastapi.testclient import TestClient
from stub_immich import KeyRecord, Library, StubImmich

from immich_people_merge.api import Dependencies, create_app
from immich_people_merge.config import Environment, SettingsStore
from immich_people_merge.immich_client import ImmichClient
from immich_people_merge.immich_schema import DatabaseStatus
from immich_people_merge.synthetic import Corpus
from immich_people_merge.workbench import Workbench

URL = "http://immich-server.example.invalid:2283"
KEY = "user-key"
ALL_PERMISSIONS = ["person.read", "person.merge", "face.read", "face.update", "asset.view", "asset.download"]


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


def default_sigint() -> None:
    """Restore the default SIGINT in a child, which pytest's own ignored SIGINT would otherwise pass on."""
    signal.signal(signal.SIGINT, signal.SIG_DFL)


def library_stub(corpus: Corpus, permissions: list[str] | None = None) -> StubImmich:
    stub = StubImmich(library=Library.from_corpus(corpus))
    stub.keys[KEY] = KeyRecord(ALL_PERMISSIONS if permissions is None else permissions, admin=False)
    return stub


def make_env(tmp_path: Path, **overrides: object) -> Environment:
    values: dict[str, object] = {
        "immich_url": URL,
        "immich_external_url": None,
        "api_key": KEY,
        "admin_api_key": None,
        "database_url": None,
        "config_dir": tmp_path / "cfg",
        "cache_dir": tmp_path / "cache",
        "port": 8080,
        "static_dir": tmp_path / "static",
    }
    values.update(overrides)
    return Environment(**values)  # type: ignore[arg-type]  # pyright: ignore[reportArgumentType]


def make_app(
    tmp_path: Path,
    stub: StubImmich,
    workbench: Workbench | None = None,
    cache_max_bytes: int = 1024**3,
    created: list[ImmichClient] | None = None,
    **env: object,
) -> tuple[TestClient, Workbench]:
    """An app over the stub. A workbench not given is loaded synchronously from the stub's face source."""
    environment = make_env(tmp_path, **env)
    if workbench is None:
        workbench = Workbench(stub.face_source())
        workbench.load()
    transport = stub.transport()

    def factory(url: str, key: str | None) -> ImmichClient:
        client = ImmichClient(url, key, transport=transport)
        if created is not None:
            created.append(client)
        return client

    deps = Dependencies(
        env=environment,
        settings=SettingsStore(environment.config_dir),
        client_factory=factory,
        database_check=lambda _url: DatabaseStatus(reachable=True, schema_ok=True),
        workbench=workbench,
        cache_max_bytes=cache_max_bytes,
    )
    return TestClient(create_app(deps)), workbench
