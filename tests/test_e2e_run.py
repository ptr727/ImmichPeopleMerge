import os
import shutil
import signal
import subprocess
import sys
import time
from pathlib import Path

import pytest
from support import default_signals

SCRIPT = Path(__file__).resolve().parent.parent / "frontend" / "e2e" / "run.sh"

pytestmark = pytest.mark.skipif(
    sys.platform == "win32" or shutil.which("bash") is None or shutil.which("node") is None,
    reason="needs bash and node, and a test cannot send SIGINT or SIGTERM on Windows",
)

FAKE_DOCKER = """#!/usr/bin/env bash
echo "$*" >> "$FAKE_DIR/calls"
case "$1 $2" in
"ps "*) echo "$FAKE_CONTAINER" ;;
"logs "*) echo "app: up" ;;
"run --rm")
    touch "$FAKE_DIR/ready"
    exec sleep 60
    ;;
esac
"""


def run_script(*args: str) -> subprocess.CompletedProcess[str]:
    return subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, timeout=30, check=False)


def test_help_exits_zero_and_names_the_statuses() -> None:
    result = run_script("--help")
    assert result.returncode == 0
    assert "64" in result.stdout
    assert result.stdout.startswith("Usage: frontend/e2e/run.sh")


@pytest.mark.parametrize(
    "arguments", [("--bogus",), ("--out",), ("--grep", "--no-build"), ("--timeout", "abc"), ("--timeout", "0")]
)
def test_a_refused_argument_exits_64(arguments: tuple[str, ...]) -> None:
    result = run_script(*arguments)
    assert result.returncode == 64
    assert "run.sh:" in result.stderr


@pytest.mark.parametrize("sent", [signal.SIGINT, signal.SIGTERM])
def test_a_signal_cleans_up_then_ends_the_script_by_that_signal(sent: signal.Signals, tmp_path: Path) -> None:
    fake_bin = tmp_path / "bin"
    fake_bin.mkdir()
    docker = fake_bin / "docker"
    docker.write_text(FAKE_DOCKER)
    docker.chmod(0o755)
    env = {
        **os.environ,
        "PATH": f"{fake_bin}{os.pathsep}{os.environ['PATH']}",
        "FAKE_DIR": str(tmp_path),
        "FAKE_CONTAINER": "still-listed",
        "E2E_RUN_BOUNDED": "1",
    }
    process = subprocess.Popen(
        ["bash", str(SCRIPT), "--no-build", "--no-large", "--no-merge", "--out", str(tmp_path / "out")],
        env=env,
        stdout=subprocess.PIPE,
        stderr=subprocess.PIPE,
        text=True,
        start_new_session=True,
        preexec_fn=default_signals,
    )
    try:
        deadline = time.monotonic() + 30
        while not (tmp_path / "ready").exists():
            assert process.poll() is None, process.communicate()
            assert time.monotonic() < deadline, "the script never reached the tests"
            time.sleep(0.05)
        os.killpg(process.pid, sent)
        output, errors = process.communicate(timeout=30)
        assert process.returncode == -sent
        assert f"interrupted by SIG{sent.name[3:]}" in errors
        calls = (tmp_path / "calls").read_text()
        assert "rm -f" in calls
        assert "network rm ipm-e2e-" in calls
        assert "left over after the run" in output
    finally:
        if process.poll() is None:
            os.killpg(process.pid, signal.SIGKILL)
            process.wait(timeout=10)
