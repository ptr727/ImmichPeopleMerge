import os
import signal
import socket
import subprocess
import sys
import time
import types
import urllib.request
from pathlib import Path
from typing import Any

import pytest
import uvicorn

from immich_people_merge import __main__ as entry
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


def test_interrupt_propagates_to_the_entry_point(monkeypatch: pytest.MonkeyPatch, tmp_path: Path) -> None:
    def interrupt(_app: object, **_kwargs: object) -> None:
        raise KeyboardInterrupt

    monkeypatch.setenv("PEOPLEMERGE_CONFIG_DIR", str(tmp_path))
    monkeypatch.setattr(uvicorn, "run", interrupt)
    with pytest.raises(KeyboardInterrupt):
        main([])


def test_a_signal_recorded_by_a_swallowed_interrupt_still_ends_the_run(
    monkeypatch: pytest.MonkeyPatch, fresh_handler: list[int]
) -> None:
    ended: list[int] = []
    monkeypatch.setattr(entry, "install_signal_handlers", lambda: None)
    monkeypatch.setattr(entry, "main", lambda: (fresh_handler.append(signal.SIGTERM), 0)[1])
    monkeypatch.setattr(entry, "reraise_signal", lambda: (ended.append(1), 143)[1])
    assert entry.run() == 143
    assert ended == [1]


@pytest.fixture
def fresh_handler(monkeypatch: pytest.MonkeyPatch) -> list[int]:
    received: list[int] = []
    monkeypatch.setattr(entry, "received", received)
    return received


def test_handler_records_the_first_signal_and_ignores_later_ones(fresh_handler: list[int]) -> None:
    with pytest.raises(KeyboardInterrupt):
        entry.on_signal(signal.SIGTERM, None)
    entry.on_signal(signal.SIGINT, None)
    assert fresh_handler == [signal.SIGTERM]


def test_handler_ignores_a_signal_that_interrupts_itself(fresh_handler: list[int]) -> None:
    nested: list[types.FrameType] = []

    def profile(frame: types.FrameType, event: str, _arg: object) -> None:
        if event == "call" and frame.f_code is entry.on_signal.__code__ and not nested:
            nested.append(frame)
            entry.on_signal(signal.SIGINT, frame)

    sys.setprofile(profile)
    try:
        with pytest.raises(KeyboardInterrupt):
            entry.on_signal(signal.SIGTERM, None)
    finally:
        sys.setprofile(None)
    assert fresh_handler == [signal.SIGTERM]


def test_an_ignored_sigint_stays_ignored(monkeypatch: pytest.MonkeyPatch) -> None:
    installed: dict[int, Any] = {}
    monkeypatch.setattr(signal, "getsignal", lambda _sig: signal.SIG_IGN)
    monkeypatch.setattr(signal, "signal", lambda sig, handler: installed.setdefault(sig, handler))
    entry.install_signal_handlers()
    assert installed == {signal.SIGTERM: entry.on_signal}


def free_port() -> int:
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return int(probe.getsockname()[1])


@pytest.mark.skipif(sys.platform == "win32", reason="a test cannot send SIGINT or SIGTERM to a process there")
@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_ends_the_server_by_that_signal(sent: signal.Signals, tmp_path: Path) -> None:
    port = free_port()
    env = {**os.environ, "PEOPLEMERGE_CONFIG_DIR": str(tmp_path), "PEOPLEMERGE_PORT": str(port)}
    process = subprocess.Popen(
        [sys.executable, "-m", "immich_people_merge"],
        env=env,
        stdout=subprocess.DEVNULL,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
    )
    try:
        deadline = time.monotonic() + 40
        while True:
            assert process.poll() is None, process.communicate()
            try:
                with urllib.request.urlopen(f"http://127.0.0.1:{port}/healthz", timeout=2):
                    break
            except OSError:
                assert time.monotonic() < deadline, "the server never answered"
                time.sleep(0.2)
        process.send_signal(sent)
        _, errors = process.communicate(timeout=30)
        assert process.returncode == -sent
        assert f"interrupted by {sent.name}" in errors
        assert "Traceback" not in errors
    finally:
        if process.poll() is None:
            process.kill()
            process.wait(timeout=10)
        if process.stderr is not None:
            process.stderr.close()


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
