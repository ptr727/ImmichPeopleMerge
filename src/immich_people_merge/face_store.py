"""In-memory face embeddings and the face to person mapping.

Embeddings never change for a face id, while the person assignments change after every merge. The store therefore
keeps the two apart: `FaceSnapshot` loads once, and `AssignmentSnapshot` is replaced as often as needed.
"""

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from datetime import datetime
from typing import Protocol

import numpy as np
from numpy.typing import NDArray

FloatMatrix = NDArray[np.float32]
IntMatrix = NDArray[np.int32]

LOOSE = -1
# Floats per normalization chunk, 16 MB as float32.
NORMALIZE_CELLS = 4 * 1024 * 1024


@dataclass(frozen=True)
class PersonRecord:
    """One person row. An empty name is stored as None, which is how Immich treats it."""

    id: str
    name: str | None
    is_hidden: bool
    feature_face_id: str | None = None


@dataclass(frozen=True)
class AssetRecord:
    """One photo, reduced to what the engine reports."""

    id: str
    local_datetime: datetime


@dataclass(frozen=True)
class FaceSnapshot:
    """Everything about faces that does not change when people are merged.

    `face_asset` holds a row into `assets`. `boxes` is x1, y1, x2, y2 and `image_sizes` is width, height.
    """

    face_ids: Sequence[str]
    embeddings: FloatMatrix
    face_asset: IntMatrix
    boxes: IntMatrix
    image_sizes: IntMatrix
    assets: Sequence[AssetRecord]


@dataclass(frozen=True)
class AssignmentSnapshot:
    """The person table and each face's person. A face missing from the mapping, or mapped to None, is loose."""

    people: Sequence[PersonRecord]
    face_person: Mapping[str, str | None]


class FaceSource(Protocol):
    """Where a store gets its data: Postgres in production, in-memory snapshots in tests."""

    def load_faces(self) -> FaceSnapshot: ...

    def load_assignments(self) -> AssignmentSnapshot: ...


class FixtureSource:
    """A `FaceSource` over snapshots held in memory. Replace `assignments` to simulate a merge."""

    def __init__(self, faces: FaceSnapshot, assignments: AssignmentSnapshot) -> None:
        self.faces = faces
        self.assignments = assignments

    def load_faces(self) -> FaceSnapshot:
        return self.faces

    def load_assignments(self) -> AssignmentSnapshot:
        return self.assignments


class FaceStore:
    """Unit-length embeddings plus per-face asset, person, box, and image size, indexed by row."""

    def __init__(self, faces: FaceSnapshot, assignments: AssignmentSnapshot) -> None:
        embeddings = np.array(faces.embeddings, dtype=np.float32)
        if embeddings.ndim != 2:
            raise ValueError(f"embeddings must be a matrix, got {embeddings.ndim} dimensions")
        # Normalizing in row chunks keeps the temporaries small, so the store's own copy is the only full-size array.
        chunk = max(1, NORMALIZE_CELLS // max(1, embeddings.shape[1]))
        for start in range(0, embeddings.shape[0], chunk):
            rows = embeddings[start : start + chunk]
            rows /= np.linalg.norm(rows, axis=1, keepdims=True)
        self.embeddings: FloatMatrix = embeddings
        self.face_ids: list[str] = list(faces.face_ids)
        self.face_index: dict[str, int] = {face_id: row for row, face_id in enumerate(self.face_ids)}
        self.face_asset: IntMatrix = np.array(faces.face_asset, dtype=np.int32)
        self.boxes: IntMatrix = np.array(faces.boxes, dtype=np.int32)
        self.image_sizes: IntMatrix = np.array(faces.image_sizes, dtype=np.int32)
        self.assets: list[AssetRecord] = list(faces.assets)
        self.assignment_generation = 0
        self._set_assignments(assignments)

    @classmethod
    def from_source(cls, source: FaceSource) -> FaceStore:
        return cls(source.load_faces(), source.load_assignments())

    @property
    def dimension(self) -> int:
        return int(self.embeddings.shape[1])

    def apply_assignments(self, assignments: AssignmentSnapshot) -> None:
        """Replace the person table and face mapping. The generation moves only when either one differs."""
        before = (self.people, self.face_person)
        self._set_assignments(assignments)
        if self.people != before[0] or not np.array_equal(self.face_person, before[1]):
            self.assignment_generation += 1

    def _set_assignments(self, assignments: AssignmentSnapshot) -> None:
        people = list(assignments.people)
        person_index = {person.id: row for row, person in enumerate(people)}
        face_person = np.full(len(self.face_ids), LOOSE, dtype=np.int32)
        for face_id, person_id in assignments.face_person.items():
            if person_id is None:
                continue
            face_person[self.face_index[face_id]] = person_index[person_id]
        self.people: list[PersonRecord] = [
            PersonRecord(person.id, person.name or None, person.is_hidden, person.feature_face_id) for person in people
        ]
        self.person_index: dict[str, int] = person_index
        self.face_person: IntMatrix = face_person
        assigned = face_person[face_person != LOOSE]
        self.person_face_counts: NDArray[np.intp] = np.bincount(assigned, minlength=len(people))
