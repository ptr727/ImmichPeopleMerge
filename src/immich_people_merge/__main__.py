"""Command line entry point: runs the web server."""

import argparse
import contextlib
import os
import signal
import sys
import types
from collections.abc import Sequence

import uvicorn

from immich_people_merge import get_version
from immich_people_merge.api import create_app, default_app_dependencies
from immich_people_merge.config import load_environment
from immich_people_merge.state import open_state


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser; the tool takes no options besides help and version."""
    parser = argparse.ArgumentParser(
        prog="immich_people_merge",
        description="Serve the ImmichPeopleMerge web app. Configuration comes from environment variables.",
    )
    parser.add_argument("--version", action="version", version=get_version())
    return parser


received: list[int] = []


def on_signal(signum: int, frame: types.FrameType | None) -> None:
    """Take SIGINT and SIGTERM on one path: record the first, raise KeyboardInterrupt, and ignore any later one."""
    if received or (frame is not None and frame.f_code is on_signal.__code__):
        return
    received.append(signum)
    raise KeyboardInterrupt


def install_signal_handlers() -> None:
    """Install on_signal for both signals, leaving a SIGINT that was inherited as ignored ignored."""
    if signal.getsignal(signal.SIGINT) is signal.default_int_handler:
        signal.signal(signal.SIGINT, on_signal)
    signal.signal(signal.SIGTERM, on_signal)


def reraise_signal() -> int:
    """Print one line naming the signal, then end the process by it; return the status where it cannot."""
    signum = received[0] if received else int(signal.SIGINT)
    print(f"immich_people_merge: interrupted by {signal.Signals(signum).name}", file=sys.stderr)
    with contextlib.suppress(OSError):
        sys.stdout.flush()
        sys.stderr.flush()
    if sys.platform == "win32":
        return 130
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
    return 128 + signum


def run() -> int:
    """Run main with the signal handlers installed; an interrupt unwinds it, then ends the process by the signal.

    The record decides after main returns, since uvicorn.run swallows the KeyboardInterrupt its own shutdown raises.
    """
    install_signal_handlers()
    try:
        status = main()
    except KeyboardInterrupt:
        return reraise_signal()
    return reraise_signal() if received else status


def main(argv: Sequence[str] | None = None) -> int:
    """Run the server until it is stopped; an interrupt propagates to run, which ends the process by the signal."""
    build_parser().parse_args(argv)
    env = load_environment()
    open_state(env.config_dir).close()
    deps = default_app_dependencies(env)
    deps.workbench.start()
    app = create_app(deps)
    uvicorn.run(app, host="0.0.0.0", port=env.port, log_level="info")
    return 0


if __name__ == "__main__":
    sys.exit(run())
