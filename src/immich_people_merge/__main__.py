"""Command line entry point: runs the web server."""

import argparse
import sys
from collections.abc import Sequence

import uvicorn

from immich_people_merge import get_version
from immich_people_merge.api import create_app, default_app_dependencies
from immich_people_merge.config import load_environment
from immich_people_merge.interrupt import run_interruptible
from immich_people_merge.state import open_state


def build_parser() -> argparse.ArgumentParser:
    """Build the argument parser; the tool takes no options besides help and version."""
    parser = argparse.ArgumentParser(
        prog="immich_people_merge",
        description="Serve the ImmichPeopleMerge web app. Configuration comes from environment variables.",
    )
    parser.add_argument("--version", action="version", version=get_version())
    return parser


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
    sys.exit(run_interruptible(main, "immich_people_merge"))
