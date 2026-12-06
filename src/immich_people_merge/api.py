"""FastAPI application: health, status, and the built frontend."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import FastAPI
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles

from immich_people_merge import get_version
from immich_people_merge.config import Environment, SettingsStore
from immich_people_merge.immich_client import ImmichClient, ImmichError, KeyInfo
from immich_people_merge.immich_schema import DatabaseStatus, check_database


class ImmichApi(Protocol):
    """The client surface the status endpoint uses."""

    def server_version(self) -> str:
        """Return the server version."""
        ...

    def api_key_info(self) -> KeyInfo:
        """Return the key's permissions."""
        ...

    def close(self) -> None:
        """Release resources."""
        ...


ClientFactory = Callable[[str, str | None], ImmichApi]
DatabaseCheck = Callable[[str | None], DatabaseStatus]


def _default_client(url: str, key: str | None) -> ImmichApi:
    return ImmichClient(url, key)


@dataclass
class Dependencies:
    """Everything the app needs from outside, replaceable in tests."""

    env: Environment
    settings: SettingsStore
    client_factory: ClientFactory = _default_client
    database_check: DatabaseCheck = check_database


def _key_status(deps: Dependencies, key: str | None) -> dict[str, Any]:
    result: dict[str, Any] = {"present": key is not None, "permissions": None, "error": None}
    if key is None or deps.env.immich_url is None:
        return result
    client = deps.client_factory(deps.env.immich_url, key)
    try:
        info = client.api_key_info()
        result["permissions"] = info.permissions
        if info.permissions is None:
            result["error"] = "Immich did not report permissions for this key"
    except ImmichError as error:
        result["error"] = str(error)
    finally:
        client.close()
    return result


def build_status(deps: Dependencies) -> dict[str, Any]:
    """Collect the status document; every failure is reported in the document, never raised."""
    settings = deps.settings.get()
    env = deps.env
    immich: dict[str, Any] = {
        "url": env.immich_url,
        "external_url": env.immich_external_url,
        "reachable": False,
        "version": None,
        "error": None,
    }
    if env.immich_url is None:
        immich["error"] = "IMMICH_URL is not set"
    else:
        client = deps.client_factory(env.immich_url, env.api_key)
        try:
            immich["version"] = client.server_version()
            immich["reachable"] = True
        except ImmichError as error:
            immich["error"] = str(error)
        finally:
            client.close()
    key = _key_status(deps, env.api_key)
    admin = _key_status(deps, env.admin_api_key)
    key_perms: list[str] = key["permissions"] or []
    admin_perms: list[str] = admin["permissions"] or []
    database = deps.database_check(env.database_url)
    return {
        "tool": {"version": get_version(), "config_dir": str(env.config_dir)},
        "settings": settings.model_dump(),
        "immich": immich,
        "key": key,
        "admin_key": admin,
        "modes": {
            "merge_enabled": "person.merge" in key_perms and not settings.dry_run,
            "settings_readable": "adminConfig.read" in admin_perms,
            "settings_writable": "adminConfig.update" in admin_perms and settings.allow_immich_config_writes,
        },
        "database": {
            "reachable": database.reachable,
            "schema_ok": database.schema_ok,
            "missing": database.missing,
            "counts": database.counts,
            "error": database.error,
        },
    }


def create_app(deps: Dependencies) -> FastAPI:
    """Build the app around injected dependencies."""
    app = FastAPI(title="ImmichPeopleMerge", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    @app.get("/api/status")
    def status() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return build_status(deps)

    static_dir = deps.env.static_dir
    if static_dir.is_dir():
        index = static_dir / "index.html"

        @app.get("/{path:path}", include_in_schema=False)
        def spa(path: str) -> Response:  # pyright: ignore[reportUnusedFunction]
            candidate = (static_dir / path).resolve()
            if path and candidate.is_file() and candidate.is_relative_to(static_dir.resolve()):
                return FileResponse(candidate)
            return FileResponse(index)

        assets = static_dir / "assets"
        if assets.is_dir():
            app.mount("/assets", StaticFiles(directory=assets), name="assets")

    return app


def default_app_dependencies(env: Environment) -> Dependencies:
    """Wire the production dependencies."""
    return Dependencies(env=env, settings=SettingsStore(env.config_dir))
