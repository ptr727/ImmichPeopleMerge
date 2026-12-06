"""FastAPI application: health, status, and the built frontend."""

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any, Protocol

from fastapi import Body, FastAPI, HTTPException
from fastapi.responses import FileResponse, Response
from fastapi.staticfiles import StaticFiles
from pydantic import BaseModel, ValidationError

from immich_people_merge import face_settings, get_version
from immich_people_merge.config import Environment, SettingsFileError, SettingsStore
from immich_people_merge.face_settings import Gates, SettingsClient, WriteRefused
from immich_people_merge.immich_client import ImmichClient, ImmichError, KeyInfo, has_permission
from immich_people_merge.immich_schema import DatabaseStatus, check_database
from immich_people_merge.state import config_changes, record_settings_change


class ImmichApi(SettingsClient, Protocol):
    """The client surface the app uses."""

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
        "tool": {"version": get_version(), "config_dir": str(env.config_dir), "settings_error": deps.settings.error},
        "settings": settings.model_dump(),
        "immich": immich,
        "key": key,
        "admin_key": admin,
        "modes": {
            "merge_enabled": has_permission(key_perms, "person.merge") and not settings.dry_run,
            "settings_readable": has_permission(admin_perms, "adminConfig.read"),
            "settings_writable": has_permission(admin_perms, "adminConfig.update")
            and settings.allow_immich_config_writes,
        },
        "database": {
            "reachable": database.reachable,
            "schema_ok": database.schema_ok,
            "missing": database.missing,
            "counts": database.counts,
            "error": database.error,
        },
    }


class SettingChange(BaseModel):
    """A requested value for one explorer setting; fingerprint is required to apply it."""

    key: str
    value: bool | int | float | str
    fingerprint: str | None = None


def _permissions(deps: Dependencies, key: str | None, name: str) -> tuple[list[str] | None, str | None]:
    """A key's permissions, or the reason they could not be read; an unset key or URL is no error here."""
    if key is None or deps.env.immich_url is None:
        return None, None
    client = deps.client_factory(deps.env.immich_url, key)
    try:
        return client.api_key_info().permissions, None
    except ImmichError as error:
        return None, f"Reading the {name}'s permissions: {error}"
    finally:
        client.close()


def _gates(deps: Dependencies) -> Gates:
    admin, admin_error = _permissions(deps, deps.env.admin_api_key, "admin key")
    user, user_error = _permissions(deps, deps.env.api_key, "API key")
    return Gates(
        admin_permissions=admin,
        user_permissions=user,
        writes_allowed=deps.settings.get().allow_immich_config_writes,
        admin_error=admin_error,
        user_error=user_error,
    )


def build_face_settings(deps: Dependencies) -> dict[str, Any]:
    """The explorer document; every failure is reported in it, never raised."""
    env = deps.env
    if env.immich_url is None:
        document = face_settings.build_document(None, None, _gates(deps), env.immich_external_url)
        document["errors"].insert(0, "IMMICH_URL is not set")
        return document
    admin = None if env.admin_api_key is None else deps.client_factory(env.immich_url, env.admin_api_key)
    user = None if env.api_key is None else deps.client_factory(env.immich_url, env.api_key)
    try:
        return face_settings.build_document(admin, user, _gates(deps), env.immich_external_url)
    finally:
        for client in (admin, user):
            if client is not None:
                client.close()


def change_setting(deps: Dependencies, change: SettingChange, *, confirm: bool) -> dict[str, Any]:
    """Preview or apply one setting change after re-checking every write gate."""
    spec = face_settings.SPEC_BY_KEY.get(change.key)
    if spec is None:
        raise WriteRefused(f"{change.key} is not a setting this tool covers", 404)
    if confirm and change.fingerprint is None:
        raise WriteRefused("Applying a change needs the fingerprint from its preview", 422)
    env = deps.env
    key = env.admin_api_key if spec.scope == "admin" else env.api_key
    if env.immich_url is None or key is None:
        raise WriteRefused("Immich or the key this setting needs is not configured", 409)
    client = deps.client_factory(env.immich_url, key)
    try:
        lock = None
        if spec.scope == "admin":
            lock = face_settings.admin_lock(face_settings.read_lock_state(client), spec.key)
        block = face_settings.write_block(spec, _gates(deps), lock)
        if block is not None:
            raise WriteRefused(block, 409)
        if not confirm:
            return face_settings.preview(spec, client, change.value)
        assert change.fingerprint is not None
        return face_settings.apply(spec, client, change.value, change.fingerprint, env.config_dir)
    except ImmichError as error:
        raise WriteRefused(f"Reading Immich failed: {error}", 502) from error
    finally:
        client.close()


def update_tool_settings(deps: Dependencies, changes: dict[str, Any]) -> dict[str, Any]:
    """Apply a partial change to the tool's own settings and audit it."""
    try:
        before, after = deps.settings.update(changes)
    except SettingsFileError as error:
        raise HTTPException(status_code=409, detail=str(error)) from error
    except ValidationError as error:
        problems = "; ".join(f"{'.'.join(str(p) for p in item['loc'])}: {item['msg']}" for item in error.errors())
        raise HTTPException(status_code=422, detail=problems) from error
    if before != after:
        record_settings_change(deps.env.config_dir, before.model_dump(), after.model_dump())
    return after.model_dump()


def create_app(deps: Dependencies) -> FastAPI:
    """Build the app around injected dependencies."""
    app = FastAPI(title="ImmichPeopleMerge", docs_url=None, redoc_url=None)

    @app.get("/healthz")
    def healthz() -> dict[str, str]:  # pyright: ignore[reportUnusedFunction]
        return {"status": "ok"}

    @app.get("/api/status")
    def status() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return build_status(deps)

    @app.get("/api/face-settings")
    def get_face_settings() -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return build_face_settings(deps)

    @app.post("/api/face-settings/preview")
    def preview_face_setting(change: SettingChange) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        try:
            return change_setting(deps, change, confirm=False)
        except WriteRefused as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    @app.post("/api/face-settings/apply")
    def apply_face_setting(change: SettingChange) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        try:
            return change_setting(deps, change, confirm=True)
        except WriteRefused as error:
            raise HTTPException(status_code=error.status, detail=str(error)) from error

    @app.get("/api/face-settings/changes")
    def face_setting_changes() -> list[dict[str, Any]]:  # pyright: ignore[reportUnusedFunction]
        return config_changes(deps.env.config_dir)

    @app.put("/api/settings")
    def put_settings(changes: dict[str, Any] = Body(...)) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]  # noqa: B008
        return update_tool_settings(deps, changes)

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
