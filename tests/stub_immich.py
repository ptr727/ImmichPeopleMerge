"""A stub Immich answering the routes the tool calls, with 3.4.2 and 4.0 behavior where they differ.

The shapes follow Immich's source at v3.4.2 and v4.0.0-rc.0. Admin config routes need an admin key with
adminConfig.read or adminConfig.update, and PUT takes the full object. 4.0 adds /admin/config/fields and refuses a
change to a locked field. 3.4.2 refuses every PUT while a config file is in use.
"""

import copy
import io
import json
import re
import threading
import time
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass, field
from typing import Any, cast

import httpx
import numpy as np

from immich_people_merge.face_store import (
    AssetEdit,
    AssignmentSnapshot,
    FaceSnapshot,
    FaceSource,
    FixtureSource,
    PersonRecord,
    faces_by_person,
)
from immich_people_merge.synthetic import Corpus
from immich_people_merge.synthetic_images import render_asset

# The key owner's id, a UUID as Immich's are.
STUB_USER_ID = "0c0c0c0c-0c0c-4c0c-8c0c-0c0c0c0c0c0c"

# Long edge in pixels per thumbnail size; fullsize is the original size and is served through a redirect.
THUMBNAIL_EDGES = {"thumbnail": 250, "preview": 1440}
IMAGE_TYPE = "image/jpeg"
_ASSET_ROUTE = re.compile(r"/api/assets/([^/]+)/(thumbnail|original)")
_FACE_ROUTE = re.compile(r"/api/faces/([^/]+)")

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
class StubPerson:
    """One mutable person of the stub's library."""

    name: str | None
    is_hidden: bool
    feature_face_id: str | None


@dataclass
class Library:
    """The people, faces, and photos a stub serves, mutable through merge and face reassignment.

    `outside_store` maps each face the store never loads, such as a hidden one, to its person.
    A merge moves those faces with the person, as Immich moves every face.
    """

    corpus: Corpus
    people: dict[str, StubPerson]
    face_person: dict[str, str | None]
    asset_rows: dict[str, int]
    asset_sizes: dict[str, tuple[int, int]]
    # The edited image is the unedited one turned clockwise by the edit's angle, as Immich turns it.
    asset_edits: dict[str, AssetEdit] = field(default_factory=lambda: {})
    outside_store: dict[str, str] = field(default_factory=lambda: {})

    @classmethod
    def from_corpus(cls, corpus: Corpus) -> Library:
        faces = corpus.faces
        people: dict[str, StubPerson] = {}
        feature: dict[str, str] = {}
        for face_id in faces.face_ids:
            person_id = corpus.assignments.face_person.get(face_id)
            if person_id is not None:
                feature.setdefault(person_id, face_id)
        for person in corpus.assignments.people:
            people[person.id] = StubPerson(person.name, person.is_hidden, feature.get(person.id))
        asset_rows = {asset.id: row for row, asset in enumerate(faces.assets)}
        _, first = np.unique(faces.face_asset, return_index=True)
        asset_sizes = {
            faces.assets[int(faces.face_asset[row])].id: (
                int(faces.image_sizes[row][0]),
                int(faces.image_sizes[row][1]),
            )
            for row in first
        }
        return cls(corpus, people, dict(corpus.assignments.face_person), asset_rows, asset_sizes)


class _LibrarySource:
    """A `FaceSource` whose assignments are the stub's current state, as Postgres would show Immich's."""

    def __init__(self, stub: StubImmich, library: Library) -> None:
        self._stub = stub
        self._library = library
        # The stub's face set never changes, so a fixture over the corpus supplies the embeddings, as copies.
        self._faces = FixtureSource(library.corpus.faces, library.corpus.assignments)

    def load_faces(self, checkpoint: Callable[[], None], expect: Callable[[int], None] | None = None) -> FaceSnapshot:
        return self._faces.load_faces(checkpoint, expect)

    def load_faces_by_id(self, face_ids: Sequence[str]) -> FaceSnapshot:
        return self._faces.load_faces_by_id(face_ids)

    def load_person_faces(self, person_ids: Sequence[str]) -> dict[str, list[str]]:
        with self._stub.lock:
            return faces_by_person(person_ids, [self._library.face_person, self._library.outside_store])

    def load_assignments(self) -> AssignmentSnapshot:
        with self._stub.lock:
            people = [
                PersonRecord(person_id, person.name, person.is_hidden, person.feature_face_id)
                for person_id, person in self._library.people.items()
            ]
            return AssignmentSnapshot(
                people=people, face_person=dict(self._library.face_person), asset_edits=dict(self._library.asset_edits)
            )


class HeldSource:
    """A `FaceSource` whose face load waits for `release`, for at most five seconds.

    It waits before the load starts, or with `after_count` once the inner source has reported its count, which is
    when it sets `counted`.
    """

    def __init__(self, inner: FaceSource, release: threading.Event, *, after_count: bool = False) -> None:
        self.inner, self.release, self.after_count = inner, release, after_count
        self.counted = threading.Event()

    def load_faces(self, checkpoint: Callable[[], None], expect: Callable[[int], None] | None = None) -> FaceSnapshot:
        if not self.after_count:
            self.release.wait(5)
            return self.inner.load_faces(checkpoint, expect)

        def report(count: int) -> None:
            if expect is not None:
                expect(count)
            self.counted.set()
            self.release.wait(5)

        return self.inner.load_faces(checkpoint, report)

    def load_faces_by_id(self, face_ids: Sequence[str]) -> FaceSnapshot:
        return self.inner.load_faces_by_id(face_ids)

    def load_person_faces(self, person_ids: Sequence[str]) -> Mapping[str, Sequence[str]]:
        return self.inner.load_person_faces(person_ids)

    def load_assignments(self) -> AssignmentSnapshot:
        return self.inner.load_assignments()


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
    # Paths answered with HTTP 500.
    fail_routes: set[str] = field(default_factory=set[str])
    # Apply a PUT, then drop the connection before answering, as a read timeout would.
    drop_put_answer: bool = False
    # Apply a PUT only when this is true; with drop_put_answer it models a write that never arrived.
    apply_puts: bool = True
    # Become unreachable once a PUT has been answered, so the verifying re-read fails.
    unreachable_after_put: bool = False
    # Seconds each PUT takes, so two writes can overlap.
    put_delay: float = 0.0
    # The people, faces, and photos behind the people, faces, merge, and image routes.
    library: Library | None = None
    # Person ids that answer a merge with error "unknown" and stay unmerged.
    merge_fail_ids: set[str] = field(default_factory=set[str])
    # Seconds each merge takes, so two calls can overlap.
    merge_delay: float = 0.0
    # Answer every merge with success and move nothing, as a server that lost the write would.
    merge_noop: bool = False
    # "missing" drops the target's entry from a merge answer and "failed" reports it as failed, with the merge applied.
    merge_anchor_result: str | None = None
    # Answer every face reassignment with success and move nothing.
    reassign_noop: bool = False
    # Face ids whose reassignment answers HTTP 400 and stays unassigned.
    reassign_fail_ids: set[str] = field(default_factory=set[str])
    # Called as hook(call_number, phase) around each merge request, with phase "before" or "after" and no lock held.
    merge_hook: Callable[[int, str], None] | None = None
    # One (start, end, ids) per merge request, with times from time.monotonic.
    merge_calls: list[tuple[float, float, list[str]]] = field(default_factory=list[tuple[float, float, list[str]]])
    # Asset ids whose image routes answer HTTP 500.
    image_fail_ids: set[str] = field(default_factory=set[str])
    lock: threading.Lock = field(default_factory=threading.Lock)
    requests: list[httpx.Request] = field(default_factory=list[httpx.Request])

    @property
    def is_v4(self) -> bool:
        return self.version[0] >= 4

    def face_source(self) -> FaceSource:
        """A face source over the library; its assignments follow every merge the stub has applied."""
        if self.library is None:
            raise ValueError("the stub has no library")
        return _LibrarySource(self, self.library)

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
            ("GET", "/api/users/me"): lambda: _ok({"id": STUB_USER_ID, "isAdmin": record.admin}),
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
        if request.url.path in self.fail_routes:
            return _error(500, "Internal server error")
        library_response = self._library_route(request, record)
        if library_response is not None:
            return library_response
        handler = handlers.get(route)
        if handler is None:
            return _error(404, f"Cannot {request.method} {request.url.path}")
        if request.method != "PUT":
            with self.lock:
                return handler()
        if self.refuse_put is not None:
            return _error(400, self.refuse_put)
        time.sleep(self.put_delay)
        with self.lock:
            response = handler() if self.apply_puts else _ok({})
            if self.unreachable_after_put:
                self.unreachable = True
        if self.drop_put_answer:
            raise httpx.ReadTimeout("stub dropped the answer", request=request)
        return response

    def _library_route(self, request: httpx.Request, record: KeyRecord) -> httpx.Response | None:
        """The routes over the library, or None for a request that is not one of them."""
        if self.library is None:
            return None
        path, method = request.url.path, request.method
        if (method, path) == ("POST", "/api/people/merge"):
            return self._perm(record, "person.merge", lambda: self._merge(request))
        face_route = _FACE_ROUTE.fullmatch(path)
        if method == "PUT" and face_route:
            return self._perm(record, "face.update", lambda: self._reassign(face_route[1], request))
        asset_route = _ASSET_ROUTE.fullmatch(path)
        if method == "GET" and asset_route:
            permission = "asset.view" if asset_route[2] == "thumbnail" else "asset.download"
            return self._perm(record, permission, lambda: self._image(asset_route[1], asset_route[2], request))
        return None

    def _merge(self, request: httpx.Request) -> httpx.Response:
        assert self.library is not None
        started = time.monotonic()
        call = len(self.merge_calls) + 1
        if self.merge_hook is not None:
            self.merge_hook(call, "before")
        time.sleep(self.merge_delay)
        body = json.loads(request.content)
        ids = body.get("ids") if isinstance(body, dict) else None
        if not isinstance(ids, list) or not all(isinstance(item, str) for item in cast("list[object]", ids)):
            return _error(400, "Validation failed")
        wanted = cast("list[str]", ids)
        response = self._merge_ids(wanted)
        self.merge_calls.append((started, time.monotonic(), wanted))
        if self.merge_hook is not None:
            self.merge_hook(call, "after")
        return response

    def _merge_ids(self, wanted: list[str]) -> httpx.Response:
        assert self.library is not None
        if len(wanted) < 2:
            return _error(400, "At least two people are required for merging")
        if len(set(wanted)) != len(wanted):
            return _error(400, "Cannot merge a person into themselves")
        with self.lock:
            library = self.library
            # Immich's access check drops an id it cannot place and reports it as no_permission.
            # The first id that passes becomes the target.
            # A missing target therefore merges the remaining people into the first source.
            # Immich's not_found outcome arises only for an id that passes the access check and then vanishes.
            # The stub does not model that case.
            results: dict[str, dict[str, Any]] = {
                person_id: {
                    "id": person_id,
                    "success": False,
                    "error": "no_permission",
                }
                for person_id in wanted
            }
            ordered = [person_id for person_id in wanted if person_id in library.people]
            if ordered:
                target_id = ordered[0]
                target = library.people[target_id]
                results[target_id] = {"id": target_id, "success": True}
                for source_id in ordered[1:]:
                    if self.merge_noop:
                        results[source_id] = {"id": source_id, "success": True}
                        continue
                    if source_id in self.merge_fail_ids:
                        results[source_id] = {"id": source_id, "success": False, "error": "unknown"}
                        continue
                    source = library.people[source_id]
                    for owner_of in (library.face_person, library.outside_store):
                        for face_id, person_id in owner_of.items():
                            if person_id == source_id:
                                owner_of[face_id] = target_id
                    # The target keeps its own name, and its feature face is never touched.
                    if not target.name and source.name:
                        target.name = source.name
                    del library.people[source_id]
                    results[source_id] = {"id": source_id, "success": True}
            if self.merge_anchor_result == "missing":
                results.pop(wanted[0], None)
            elif self.merge_anchor_result == "failed":
                results[wanted[0]] = {"id": wanted[0], "success": False, "error": "unknown"}
            return _ok(list(results.values()))

    def _reassign(self, person_id: str, request: httpx.Request) -> httpx.Response:
        assert self.library is not None
        body = json.loads(request.content)
        face_id = body.get("id") if isinstance(body, dict) else None
        if not isinstance(face_id, str):
            return _error(400, "Validation failed")
        if face_id in self.reassign_fail_ids:
            return _error(400, "Not found or no face.update access")
        if self.reassign_noop:
            return _ok({"id": person_id, "name": "", "isHidden": False, "thumbnailPath": ""})
        with self.lock:
            library = self.library
            person = library.people.get(person_id)
            if person is None:
                return _error(400, "Not found or no person.update access")
            if face_id not in library.face_person:
                return _error(400, "Not found or no face.update access")
            old_id = library.face_person[face_id]
            library.face_person[face_id] = person_id
            # Immich's reassignFacesById gives a person without a feature face the face that moved to it.
            # It gives the person that lost its feature face another of its own, or none.
            if person.feature_face_id is None:
                person.feature_face_id = face_id
            old = library.people.get(old_id) if old_id is not None else None
            if old is not None and old_id != person_id and old.feature_face_id == face_id:
                old.feature_face_id = next(
                    (other for other, owner in library.face_person.items() if owner == old_id), None
                )
            return _ok({"id": person_id, "name": person.name or "", "isHidden": person.is_hidden, "thumbnailPath": ""})

    def _image(self, asset_id: str, route: str, request: httpx.Request) -> httpx.Response:
        assert self.library is not None
        size = request.url.params.get("size", "thumbnail")
        if route == "thumbnail" and size not in (*THUMBNAIL_EDGES, "fullsize"):
            return _error(400, "Validation failed")
        with self.lock:
            dimensions = self.library.asset_sizes.get(asset_id)
            row = self.library.asset_rows.get(asset_id)
            edit = self.library.asset_edits.get(asset_id)
        if dimensions is None or row is None:
            return _error(400, "Not found or no asset.view access")
        if asset_id in self.image_fail_ids:
            return _error(500, "Internal server error")
        if route == "thumbnail" and size == "fullsize":
            return httpx.Response(302, headers={"location": f"/api/assets/{asset_id}/original"})
        width, height = dimensions
        if route == "thumbnail":
            scale = THUMBNAIL_EDGES[size] / max(width, height)
            width, height = max(1, round(width * scale)), max(1, round(height * scale))
        image = render_asset(self.library.corpus, row, width, height)
        if edit is not None and request.url.params.get("edited") == "true":
            image = image.rotate(-edit.angle, expand=True)
        out = io.BytesIO()
        image.save(out, "JPEG", quality=80)
        return httpx.Response(200, content=out.getvalue(), headers={"content-type": IMAGE_TYPE})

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
