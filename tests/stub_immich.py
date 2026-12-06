"""A stub Immich answering the routes the tool calls, with 3.4.2 and 4.0 behavior where they differ.

The shapes follow Immich's source at v3.4.2 and v4.0.0-rc.0: admin config routes need an admin key with
adminConfig.read or adminConfig.update, PUT takes the full object, 4.0 adds /admin/config/fields and refuses a
change to a locked field, and 3.4.2 refuses every PUT while a config file is in use.
"""

import copy
import json
from dataclasses import dataclass, field
from typing import Any, cast

import httpx

DEFAULT_CONFIG: dict[str, Any] = {
    "machineLearning": {
        "enabled": True,
        "url": ["http://immich-machine-learning:3003"],
        "clip": {"enabled": True, "modelName": "ViT-B-32__openai"},
        "facialRecognition": {
            "enabled": True,
            "modelName": "buffalo_l",
            "minScore": 0.7,
            "maxDistance": 0.5,
            "minFaces": 3,
        },
    },
    "job": {"faceDetection": {"concurrency": 2}},
}

DEFAULT_PREFERENCES: dict[str, Any] = {
    "people": {"enabled": True, "sidebarWeb": False, "minimumFaces": 3},
    "tags": {"enabled": False},
}


@dataclass
class KeyRecord:
    """One API key: its permissions, whether its owner is an admin, and its owner's preferences."""

    permissions: list[str]
    admin: bool = True
    preferences: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_PREFERENCES))


@dataclass
class StubImmich:
    """In-memory Immich state behind an httpx transport."""

    version: tuple[int, int, int] = (3, 4, 2)
    keys: dict[str, KeyRecord] = field(default_factory=dict[str, KeyRecord])
    config: dict[str, Any] = field(default_factory=lambda: copy.deepcopy(DEFAULT_CONFIG))
    config_file: bool = False
    locked: set[str] = field(default_factory=set[str])
    queues: list[dict[str, Any]] = field(default_factory=list[dict[str, Any]])
    unreachable: bool = False
    report_permissions: bool = True
    # A key whose next config PUT also changes this dotted path, to model a concurrent edit or a bad write.
    drift_on_put: tuple[str, object] | None = None
    # Answer every PUT with this error, as a server-side validation failure would.
    refuse_put: str | None = None
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])

    @property
    def is_v4(self) -> bool:
        return self.version[0] >= 4

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)

    def handle(self, request: httpx.Request) -> httpx.Response:
        self.requests.append(request)
        if self.unreachable:
            raise httpx.ConnectError("stub is unreachable", request=request)
        record = self.keys.get(request.headers.get("x-api-key", ""))
        if record is None:
            return _error(401, "Invalid API key")
        route = (request.method, request.url.path)
        handlers = {
            ("GET", "/api/server/version"): lambda: _ok(
                dict(zip(("major", "minor", "patch"), self.version, strict=True))
            ),
            ("GET", "/api/server/features"): lambda: _ok({"configFile": self.config_file, "facialRecognition": True}),
            ("GET", "/api/users/me"): lambda: _ok({"id": "user-1", "isAdmin": record.admin}),
            ("GET", "/api/api-keys/me"): lambda: self._key_info(record),
            ("GET", "/api/admin/config"): lambda: self._admin(record, "adminConfig.read", lambda: _ok(self.config)),
            ("GET", "/api/admin/config/defaults"): lambda: self._admin(
                record, "adminConfig.read", lambda: _ok(DEFAULT_CONFIG)
            ),
            ("PUT", "/api/admin/config"): lambda: self._admin(record, "adminConfig.update", lambda: self._put(request)),
            ("GET", "/api/users/me/preferences"): lambda: self._perm(
                record, "userPreference.read", lambda: _ok(record.preferences)
            ),
            ("PUT", "/api/users/me/preferences"): lambda: self._perm(
                record, "userPreference.update", lambda: self._put_preferences(record, request)
            ),
            ("GET", "/api/queues"): lambda: self._admin(record, "queue.read", lambda: _ok(self.queues)),
        }
        if self.is_v4:
            handlers[("GET", "/api/admin/config/fields")] = lambda: self._admin(
                record, "adminConfig.read", lambda: _ok(self._fields())
            )
        if request.method == "PUT" and self.refuse_put is not None:
            return _error(400, self.refuse_put)
        handler = handlers.get(route)
        if handler is None:
            return _error(404, f"Cannot {request.method} {request.url.path}")
        return handler()

    def _key_info(self, record: KeyRecord) -> httpx.Response:
        if not self.report_permissions:
            return _ok({"id": "key-1", "name": "stub"})
        return _ok({"id": "key-1", "name": "stub", "permissions": record.permissions})

    @staticmethod
    def _perm(record: KeyRecord, permission: str, then: Any) -> httpx.Response:
        if "all" not in record.permissions and permission not in record.permissions:
            return _error(403, f"Missing required permission: {permission}")
        return cast("httpx.Response", then())

    def _admin(self, record: KeyRecord, permission: str, then: Any) -> httpx.Response:
        if not record.admin:
            return _error(403, "Forbidden")
        return self._perm(record, permission, then)

    def _fields(self) -> list[dict[str, Any]]:
        rows: list[dict[str, Any]] = []
        for key, value in _flatten(self.config).items():
            default = _flatten(DEFAULT_CONFIG).get(key)
            sources: list[dict[str, Any]] = [{"source": "default", "value": default}]
            if value != default:
                sources.append({"source": "database", "value": value})
            if key in self.locked:
                sources.append({"source": "file", "value": value})
            rows.append(
                {
                    "key": key,
                    "envName": "IMMICH_CONFIG_" + key.replace(".", "_").upper(),
                    "value": value,
                    "sources": sources,
                    "isEditable": key not in self.locked,
                }
            )
        return rows

    def _put(self, request: httpx.Request) -> httpx.Response:
        if not self.is_v4 and self.config_file:
            return _error(400, "Cannot update configuration while IMMICH_CONFIG_FILE is in use")
        body = json.loads(request.content)
        if not isinstance(body, dict) or set(_flatten(cast("dict[str, Any]", body))) != set(_flatten(self.config)):
            return _error(400, "Validation failed")
        incoming = _flatten(cast("dict[str, Any]", body))
        current = _flatten(self.config)
        changed_locked = sorted(key for key in self.locked if incoming.get(key) != current.get(key))
        if changed_locked:
            message = "Cannot update properties set by the config file or an environment variable: "
            return _error(400, message + ", ".join(changed_locked))
        self.config = cast("dict[str, Any]", body)
        if self.drift_on_put is not None:
            path, value = self.drift_on_put
            _set(self.config, path, value)
        return _ok(self.config)

    def _put_preferences(self, record: KeyRecord, request: httpx.Request) -> httpx.Response:
        body = json.loads(request.content)
        if not isinstance(body, dict):
            return _error(400, "Validation failed")
        for key, value in _flatten(cast("dict[str, Any]", body)).items():
            _set(record.preferences, key, value)
        return _ok(record.preferences)


def _set(document: dict[str, Any], dotted: str, value: object) -> None:
    node = document
    parts = dotted.split(".")
    for part in parts[:-1]:
        node = node.setdefault(part, {})
    node[parts[-1]] = value


def _flatten(document: dict[str, Any], prefix: str = "") -> dict[str, object]:
    flat: dict[str, object] = {}
    for key, value in document.items():
        dotted = f"{prefix}.{key}" if prefix else key
        if isinstance(value, dict) and value:
            flat.update(_flatten(cast("dict[str, Any]", value), dotted))
        else:
            flat[dotted] = value
    return flat


def _ok(body: object) -> httpx.Response:
    return httpx.Response(200, json=copy.deepcopy(body))


def _error(status: int, message: str) -> httpx.Response:
    return httpx.Response(status, json={"message": message, "statusCode": status})


def face_queues(detection_active: int = 0, recognition_waiting: int = 0) -> list[dict[str, Any]]:
    """Queue rows shaped as GET /api/queues returns them."""

    def row(name: str, active: int, waiting: int) -> dict[str, Any]:
        stats = {"active": active, "completed": 0, "failed": 0, "delayed": 0, "waiting": waiting, "paused": 0}
        return {"name": name, "isPaused": False, "statistics": stats}

    return [
        row("thumbnailGeneration", 0, 0),
        row("faceDetection", detection_active, 0),
        row("facialRecognition", 0, recognition_waiting),
    ]
