"""Serve the stub Immich and the app wired to it over real HTTP, for browser tests and manual review.

    uv run python tests/stub_server.py --corpus small --stub-port 2283 --app-port 8080

The stub holds a synthetic library, and the app reads its faces from that library.
A merge made through the stub therefore shows in the next search.
Stop it with SIGINT or SIGTERM. Both shut the servers down, then end the process by that signal.
"""

import argparse
import contextlib
import os
import signal
import sys
import tempfile
import threading
import time
from collections.abc import Sequence
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path
from types import FrameType

import httpx
import uvicorn
from stub_immich import KeyRecord, Library, StubImmich

from immich_people_merge import synthetic
from immich_people_merge.api import Dependencies, create_app
from immich_people_merge.config import Environment, Settings, SettingsStore
from immich_people_merge.immich_schema import DatabaseStatus
from immich_people_merge.workbench import Workbench

MAIN_KEY = "stub-main-key"
ADMIN_KEY = "stub-admin-key"
MAIN_PERMISSIONS = [
    "user.read",
    "person.read",
    "person.merge",
    "face.read",
    "face.update",
    "asset.read",
    "asset.view",
    "asset.download",
    "userPreference.read",
    "userPreference.update",
]
ADMIN_PERMISSIONS = ["adminConfig.read", "adminConfig.update", "queue.read"]
HOP_BY_HOP = {"transfer-encoding", "connection", "content-length", "keep-alive"}
HOST = "127.0.0.1"
# Seconds the app gets to bind its port before the run is abandoned.
START_TIMEOUT = 10.0
# The distance cap of the app out of the box, which the seeded candidate list is computed at.
DEFAULT_CAP = Settings().default_distance_cap


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="stub_server.py", description="Serve the stub Immich and the app wired to it over real HTTP."
    )
    parser.add_argument("--host", default=HOST, help="address both servers bind (default 127.0.0.1)")
    parser.add_argument("--stub-port", type=int, default=2283, help="port of the stub Immich (default 2283)")
    parser.add_argument("--app-port", type=int, default=8080, help="port of the app (default 8080)")
    parser.add_argument("--corpus", choices=("small", "large"), default="small", help="synthetic corpus size")
    parser.add_argument("--seed", type=int, default=0, help="corpus seed (default 0)")
    parser.add_argument(
        "--merge-delay",
        type=float,
        default=0.0,
        metavar="SECONDS",
        help="seconds each stub merge call takes, so a run shows progress for a while (default 0)",
    )
    parser.add_argument(
        "--merge-fail-positions",
        type=_positions,
        default=[],
        metavar="N,N",
        help=(
            "comma-separated 1-based positions in the candidate list whose people the stub fails to merge. "
            "The list is the one /api/candidates answers at the default cap for the anchor that is first in "
            "/api/people, people only (faces skipped), in the order the engine returns them. "
            "The ids are printed at startup."
        ),
    )
    parser.add_argument(
        "--live",
        action="store_true",
        help="start with dry_run false in the app's settings, so a merge reaches the stub (default: dry run)",
    )
    parser.add_argument("--static-dir", type=Path, default=Path("frontend/dist"), help="built frontend to serve")
    return parser


def _positions(text: str) -> list[int]:
    """Parse a comma-separated list of positive integers."""
    try:
        positions = [int(part) for part in text.split(",")]
    except ValueError as error:
        raise argparse.ArgumentTypeError(f"{text!r} is not a comma-separated list of integers") from error
    if not positions or any(position < 1 for position in positions):
        raise argparse.ArgumentTypeError("positions start at 1")
    return positions


def seed_merge_failures(
    stub: StubImmich, workbench: Workbench, positions: Sequence[int], cap: float
) -> tuple[str, list[str]]:
    """Fail the merge of the people at 1-based positions of the first listed person's candidates.

    The workbench must be loaded. Returns the anchor id and the ids that were seeded.
    """
    first = workbench.people(limit=1).people
    if not first:
        raise ValueError("the library has no people")
    anchor = first[0].id
    people = [
        candidate.id for candidate in workbench.search(anchor, cap).result.candidates if candidate.kind == "person"
    ]
    if max(positions) > len(people):
        raise ValueError(
            f"the first anchor has {len(people)} candidate people, so position {max(positions)} is out of range"
        )
    seeded = [people[position - 1] for position in positions]
    stub.merge_fail_ids.update(seeded)
    return anchor, seeded


def make_handler(stub: StubImmich) -> type[BaseHTTPRequestHandler]:
    """A request handler that adapts each HTTP request to an httpx request for the stub."""

    class Handler(BaseHTTPRequestHandler):
        protocol_version = "HTTP/1.1"

        def _serve(self) -> None:
            length = int(self.headers.get("Content-Length") or 0)
            body = self.rfile.read(length) if length else b""
            request = httpx.Request(
                self.command,
                f"http://{self.headers.get('Host') or HOST}{self.path}",
                headers=list(self.headers.items()),
                content=body,
            )
            try:
                response = stub.handle(request)
            except httpx.HTTPError:
                # An unreachable stub answers by dropping the connection, as a dead server would.
                self.close_connection = True
                return
            self.send_response(response.status_code)
            for name, value in response.headers.items():
                if name.lower() not in HOP_BY_HOP:
                    self.send_header(name, value)
            self.send_header("Content-Length", str(len(response.content)))
            self.end_headers()
            self.wfile.write(response.content)

        do_GET = do_POST = do_PUT = do_DELETE = _serve  # noqa: N815

        def log_message(self, format: str, *args: object) -> None:
            pass

    return Handler


def build_stub(corpus_name: str, seed: int) -> StubImmich:
    corpus = synthetic.large(seed) if corpus_name == "large" else synthetic.small(seed)
    stub = StubImmich(version=(3, 4, 2), library=Library.from_corpus(corpus))
    stub.keys[MAIN_KEY] = KeyRecord(MAIN_PERMISSIONS, admin=False)
    stub.keys[ADMIN_KEY] = KeyRecord(ADMIN_PERMISSIONS)
    return stub


def main(argv: Sequence[str] | None = None) -> int:
    """Run both servers until a signal arrives; `run` makes the signal raise KeyboardInterrupt, which unwinds this."""
    args = build_parser().parse_args(argv)
    stub = build_stub(args.corpus, args.seed)
    assert stub.library is not None
    stub.merge_delay = args.merge_delay
    faces = stub.library.corpus.faces
    workbench = Workbench(stub.face_source())
    if args.merge_fail_positions:
        workbench.load()
        try:
            anchor, seeded = seed_merge_failures(stub, workbench, args.merge_fail_positions, DEFAULT_CAP)
        except ValueError as error:
            print(f"stub_server: --merge-fail-positions: {error}", file=sys.stderr)
            return 1
        print(f"merge failures seeded for anchor {anchor}: {', '.join(seeded)}", flush=True)
    try:
        stub_http = ThreadingHTTPServer((args.host, args.stub_port), make_handler(stub))
    except OSError as error:
        print(f"stub_server: cannot bind the stub Immich to {args.host}:{args.stub_port}: {error}", file=sys.stderr)
        return 1
    stub_http.daemon_threads = True
    # The app reaches the stub on a loopback address even when both servers listen on every interface.
    stub_url = f"http://{HOST}:{stub_http.server_address[1]}"
    with tempfile.TemporaryDirectory(prefix="stub-server-") as scratch:
        env = Environment(
            immich_url=stub_url,
            immich_external_url=stub_url,
            api_key=MAIN_KEY,
            admin_api_key=ADMIN_KEY,
            database_url=None,
            config_dir=Path(scratch) / "config",
            cache_dir=Path(scratch) / "cache",
            port=args.app_port,
            static_dir=args.static_dir,
        )
        counts = {"faces": len(faces.face_ids), "people": len(stub.library.people)}
        settings = SettingsStore(env.config_dir)
        if args.live:
            settings.update({"dry_run": False})
        deps = Dependencies(
            env=env,
            settings=settings,
            database_check=lambda _url: DatabaseStatus(reachable=True, schema_ok=True, counts=counts),
            workbench=workbench,
        )
        server = uvicorn.Server(
            uvicorn.Config(create_app(deps), host=args.host, port=args.app_port, log_level="warning")
        )
        threads = [
            threading.Thread(target=stub_http.serve_forever, name="stub-http", daemon=True),
            threading.Thread(target=server.run, name="app", daemon=True),
        ]
        started: list[threading.Thread] = []
        try:
            workbench.start()
            for thread in threads:
                thread.start()
                started.append(thread)
            deadline = time.monotonic() + START_TIMEOUT
            while not server.started and threads[1].is_alive() and time.monotonic() < deadline:
                time.sleep(0.05)
            if not server.started:
                print(
                    f"stub_server: the app did not start on {args.host}:{args.app_port}, is the port in use?",
                    file=sys.stderr,
                )
                return 1
            print(f"stub Immich: http://{args.host}:{stub_http.server_address[1]}", flush=True)
            print(f"app: http://{args.host}:{args.app_port}", flush=True)
            while True:
                time.sleep(1)
        finally:
            server.should_exit = True
            if threads[0] in started:
                stub_http.shutdown()
            for thread in started:
                thread.join(timeout=10)
            stub_http.server_close()


received: list[int] = []


def on_signal(signum: int, frame: FrameType | None) -> None:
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
    print(f"stub_server: interrupted by {signal.Signals(signum).name}", file=sys.stderr)
    with contextlib.suppress(OSError):
        sys.stdout.flush()
        sys.stderr.flush()
    if sys.platform == "win32":
        return 130
    signal.signal(signum, signal.SIG_DFL)
    os.kill(os.getpid(), signum)
    return 128 + signum


def run() -> int:
    """Run main with the signal handlers installed; an interrupt unwinds it, then ends the process by the signal."""
    install_signal_handlers()
    try:
        return main()
    except KeyboardInterrupt:
        return reraise_signal()


if __name__ == "__main__":
    sys.exit(run())
