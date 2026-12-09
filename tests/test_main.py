from pathlib import Path
from typing import Any

import pytest
import uvicorn

from immich_people_merge.__main__ import build_parser, main


def test_help_names_program(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--help"])
    assert exit_info.value.code == 0
    assert "usage: immich_people_merge" in capsys.readouterr().out


def test_unknown_argument_rejected(capsys: pytest.CaptureFixture[str]) -> None:
    with pytest.raises(SystemExit) as exit_info:
        main(["--bogus"])
    assert exit_info.value.code != 0
    assert "--bogus" in capsys.readouterr().err


def test_parser_has_version() -> None:
    assert build_parser().prog == "immich_people_merge"


def test_main_runs_server(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    calls: list[dict[str, Any]] = []
    monkeypatch.setenv("PEOPLEMERGE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setenv("PEOPLEMERGE_PORT", "9999")
    monkeypatch.setattr(uvicorn, "run", lambda _app, **kwargs: calls.append(kwargs))  # pyright: ignore[reportUnknownLambdaType]
    assert main([]) == 0
    assert calls[0]["port"] == 9999
    assert (tmp_path / "state.db").exists()


def test_interrupt_exits_130(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def interrupt(_app: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setenv("PEOPLEMERGE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(uvicorn, "run", interrupt)
    assert main([]) == 130


def test_main_starts_the_workbench(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    from fastapi import FastAPI
    from fastapi.testclient import TestClient

    apps: list[FastAPI] = []
    monkeypatch.setenv("PEOPLEMERGE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(uvicorn, "run", lambda app, **_kwargs: apps.append(app))  # pyright: ignore[reportUnknownLambdaType]
    started: list[bool] = []
    from immich_people_merge.workbench import Workbench

    original = Workbench.start
    monkeypatch.setattr(Workbench, "start", lambda self: (started.append(True), original(self))[1])
    assert main([]) == 0
    assert started == [True]
    body = TestClient(apps[0]).get("/api/store").json()
    assert body["state"] == "unconfigured"
