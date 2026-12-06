from datetime import datetime

import numpy as np
import pytest

from immich_people_merge.face_store import (
    AssetRecord,
    AssignmentSnapshot,
    FaceSnapshot,
    FaceStore,
    FixtureSource,
    PersonRecord,
)


def build_faces(embeddings: list[list[float]] | None = None) -> FaceSnapshot:
    rows = embeddings or [[3.0, 4.0], [0.0, 2.0], [1.0, 0.0]]
    count = len(rows)
    return FaceSnapshot(
        face_ids=[f"f{i}" for i in range(count)],
        embeddings=np.array(rows, dtype=np.float32),
        face_asset=np.array([i % 2 for i in range(count)], dtype=np.int32),
        boxes=np.tile(np.array([1, 2, 3, 4], dtype=np.int32), (count, 1)),
        image_sizes=np.tile(np.array([100, 80], dtype=np.int32), (count, 1)),
        assets=[AssetRecord("a0", datetime(2020, 1, 2)), AssetRecord("a1", datetime(2021, 3, 4))],
    )


def build_assignments() -> AssignmentSnapshot:
    return AssignmentSnapshot(
        people=[PersonRecord("p0", "", False), PersonRecord("p1", "Ann", True)],
        face_person={"f0": "p0", "f1": "p1", "f2": None},
    )


def test_store_normalizes_and_indexes() -> None:
    faces = build_faces()
    store = FaceStore.from_source(FixtureSource(faces, build_assignments()))
    assert store.dimension == 2
    assert np.allclose(np.linalg.norm(store.embeddings, axis=1), 1.0)
    assert faces.embeddings[0, 0] == 3.0
    assert store.face_index == {"f0": 0, "f1": 1, "f2": 2}
    assert store.face_person.tolist() == [0, 1, -1]
    assert store.person_face_counts.tolist() == [1, 1]
    assert store.people[0].name is None
    assert store.people[1].name == "Ann"
    assert store.assignment_generation == 0


def test_apply_assignments_replaces_mapping_and_bumps_generation() -> None:
    store = FaceStore(build_faces(), build_assignments())
    store.apply_assignments(
        AssignmentSnapshot(people=[PersonRecord("p9", "Zed", False)], face_person={"f0": "p9", "f1": "p9", "f2": "p9"})
    )
    assert store.assignment_generation == 1
    assert store.person_index == {"p9": 0}
    assert store.person_face_counts.tolist() == [3]


def test_unchanged_assignments_keep_the_generation() -> None:
    store = FaceStore(build_faces(), build_assignments())
    store.apply_assignments(build_assignments())
    assert store.assignment_generation == 0
    renamed = AssignmentSnapshot(
        [PersonRecord("p0", "", False), PersonRecord("p1", "Bea", True)], {"f0": "p0", "f1": "p1"}
    )
    store.apply_assignments(renamed)
    assert store.assignment_generation == 1
    moved = AssignmentSnapshot(renamed.people, {"f0": "p0", "f1": "p0"})
    store.apply_assignments(moved)
    assert store.assignment_generation == 2


def test_store_rejects_a_non_matrix_embedding_array() -> None:
    faces = build_faces()
    flat = FaceSnapshot(
        ["f0"], np.zeros(3, dtype=np.float32), faces.face_asset, faces.boxes, faces.image_sizes, faces.assets
    )
    with pytest.raises(ValueError, match="must be a matrix"):
        FaceStore(flat, build_assignments())


def test_normalization_in_chunks_matches_whole_matrix(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("immich_people_merge.face_store.NORMALIZE_CELLS", 4)
    rows = [[3.0, 4.0], [0.0, 2.0], [1.0, 1.0]]
    store = FaceStore(build_faces(rows), build_assignments())
    expected = np.array(rows, dtype=np.float32)
    expected /= np.linalg.norm(expected, axis=1, keepdims=True)
    assert np.array_equal(store.embeddings, expected)


def test_empty_store_is_allowed() -> None:
    empty = FaceSnapshot(
        [],
        np.empty((0, 4), dtype=np.float32),
        np.empty(0, np.int32),
        np.empty((0, 4), np.int32),
        np.empty((0, 2), np.int32),
        [],
    )
    store = FaceStore(empty, AssignmentSnapshot([], {}))
    assert store.face_person.size == 0
    assert store.person_face_counts.size == 0
