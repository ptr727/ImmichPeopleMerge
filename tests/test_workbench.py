import itertools
import threading
import time
from collections import Counter
from datetime import datetime, timedelta

import pytest
from support import KEY, URL, library_stub

from immich_people_merge.face_store import (
    AssignmentSnapshot,
    FaceSnapshot,
    FaceSource,
    FixtureSource,
    PersonRecord,
)
from immich_people_merge.immich_client import ImmichClient
from immich_people_merge.synthetic import Corpus
from immich_people_merge.workbench import NotLoading, NotReady, Searched, UnknownIdError, Workbench


def loaded(corpus: Corpus) -> Workbench:
    bench = Workbench(FixtureSource(corpus.faces, corpus.assignments))
    assert bench.load().state == "ready"
    return bench


class FailingSource:
    def load_faces(self) -> FaceSnapshot:
        raise RuntimeError("database is gone")

    def load_assignments(self) -> AssignmentSnapshot:
        raise AssertionError("not reached")


class SlowSource:
    def __init__(self, inner: FaceSource, release: threading.Event) -> None:
        self.inner, self.release = inner, release

    def load_faces(self) -> FaceSnapshot:
        self.release.wait(5)
        return self.inner.load_faces()

    def load_assignments(self) -> AssignmentSnapshot:
        return self.inner.load_assignments()


def test_unconfigured_has_a_reason_and_refuses_calls() -> None:
    bench = Workbench(None, "no source here")
    status = bench.status()
    assert (status.state, status.error) == ("unconfigured", "no source here")
    bench.start()
    assert bench.load().state == "unconfigured"
    assert bench.wait(0.1)
    with pytest.raises(NotReady) as caught:
        bench.people()
    assert caught.value.state == "unconfigured"
    assert caught.value.error == "no source here"


def test_every_read_refuses_before_ready() -> None:
    bench = Workbench(None)
    calls = [
        lambda: bench.search("x", 0.3),
        bench.refresh,
        lambda: bench.person("x"),
        lambda: bench.person_faces("x"),
        lambda: bench.asset_faces("x"),
        lambda: bench.face("x"),
        lambda: bench.has_asset("x"),
    ]
    for call in calls:
        with pytest.raises(NotReady):
            call()


def test_loading_then_ready_in_the_background(corpus: Corpus) -> None:
    release = threading.Event()
    bench = Workbench(SlowSource(FixtureSource(corpus.faces, corpus.assignments), release))
    bench.start()
    assert bench.status().state == "loading"
    with pytest.raises(NotReady) as caught:
        bench.people()
    assert caught.value.state == "loading"
    bench.start()
    release.set()
    assert bench.wait(10)
    status = bench.status()
    assert status.state == "ready"
    assert status.faces == len(corpus.faces.face_ids)
    assert status.people == len(corpus.assignments.people)
    assert status.named_people == sum(1 for person in corpus.assignments.people if person.name)
    assert status.loose_faces == sum(1 for person in corpus.assignments.face_person.values() if person is None)
    assert status.dimension == corpus.faces.embeddings.shape[1]
    bench.start()
    assert bench.status().state == "ready"
    assert bench.load().state == "ready"


def test_a_failing_load_becomes_the_error_state() -> None:
    bench = Workbench(FailingSource())
    status = bench.load()
    assert status.state == "error"
    assert status.error == "RuntimeError: database is gone"
    with pytest.raises(NotReady) as caught:
        bench.people()
    assert caught.value.state == "error"
    assert "database is gone" in str(caught.value)


class FlakySource:
    """Fails its first face load, then answers from the wrapped source."""

    def __init__(self, inner: FaceSource) -> None:
        self.inner, self.failures = inner, 1

    def load_faces(self) -> FaceSnapshot:
        if self.failures:
            self.failures -= 1
            raise RuntimeError("database is gone")
        return self.inner.load_faces()

    def load_assignments(self) -> AssignmentSnapshot:
        return self.inner.load_assignments()


def test_refresh_after_a_failed_load_restarts_the_load(corpus: Corpus) -> None:
    bench = Workbench(FlakySource(FixtureSource(corpus.faces, corpus.assignments)))
    assert bench.load().state == "error"
    release = bench.refresh()
    assert release.state in ("loading", "ready")
    assert bench.wait(10)
    assert bench.status().state == "ready"
    assert bench.status().faces == len(corpus.faces.face_ids)


def test_refresh_while_unconfigured_still_refuses() -> None:
    with pytest.raises(NotReady):
        Workbench(None, "no source").refresh()


def test_a_failed_load_can_start_again(corpus: Corpus) -> None:
    source = FixtureSource(corpus.faces, corpus.assignments)
    bench = Workbench(source)
    assert bench.load().state == "ready"
    broken = Workbench(FailingSource())
    broken.load()
    broken._source = source  # pyright: ignore[reportPrivateUsage]
    broken.start()
    assert broken.wait(10)
    assert broken.status().state == "ready"


def test_people_order_named_first_then_by_face_count(corpus: Corpus) -> None:
    bench = loaded(corpus)
    page = bench.people(limit=500)
    names = [person.name for person in page.people if person.name]
    assert names == sorted(names, key=str.casefold)
    first_unnamed = next(i for i, person in enumerate(page.people) if person.name is None)
    assert all(person.name is not None for person in page.people[:first_unnamed])
    counts = [person.face_count for person in page.people[first_unnamed:]]
    assert counts == sorted(counts, reverse=True)
    assert all(person.face_count >= 1 for person in page.people)
    assert all(person.thumbnail_face_id for person in page.people)


def test_people_without_faces_are_left_out_and_feature_face_wins(corpus: Corpus) -> None:
    people = list(corpus.assignments.people)
    empty = PersonRecord("00000000-0000-4000-8000-0000000000aa", "Nobody", False)
    target = people[0]
    own_faces = [face for face, person in corpus.assignments.face_person.items() if person == target.id]
    featured = PersonRecord(target.id, target.name, target.is_hidden, own_faces[-1])
    assignments = AssignmentSnapshot([featured, empty, *people[1:]], corpus.assignments.face_person)
    bench = Workbench(FixtureSource(corpus.faces, assignments))
    bench.load()
    page = bench.people(limit=500)
    assert empty.id not in {person.id for person in page.people}
    assert page.total == len(people)
    assert bench.person(target.id).thumbnail_face_id == own_faces[-1]
    other = people[1]
    first_face = next(face for face, person in corpus.assignments.face_person.items() if person == other.id)
    assert bench.person(other.id).thumbnail_face_id == first_face


def test_people_query_matches_name_substring_or_id_prefix(corpus: Corpus) -> None:
    bench = loaded(corpus)
    assert {person.name for person in bench.people("person 1").people} >= {"Person 1"}
    assert all("person 1" in (person.name or "").casefold() for person in bench.people("PERSON 1").people)
    some = bench.people(limit=1).people[0]
    assert [person.id for person in bench.people(some.id).people] == [some.id]
    assert bench.people("no such name anywhere").total == 0


def test_people_paging_reports_the_total(corpus: Corpus) -> None:
    bench = loaded(corpus)
    everyone = bench.people(limit=500)
    page = bench.people(limit=10)
    assert page.total == everyone.total
    assert len(page.people) == 10
    assert page.people == everyone.people[:10]


def test_person_lookup(corpus: Corpus) -> None:
    bench = loaded(corpus)
    person = bench.person(corpus.largest_person[0])
    assert person.name == "Person 0"
    assert person.face_count == sum(1 for p in corpus.assignments.face_person.values() if p == person.id)
    with pytest.raises(UnknownIdError):
        bench.person("nobody")


def test_person_faces_by_date_then_by_distance_from_a_date(corpus: Corpus) -> None:
    bench = loaded(corpus)
    person_id = corpus.largest_person[0]
    by_date = bench.person_faces(person_id, None, 1000)
    dates = [face.photo_date for face in by_date.faces]
    assert dates == sorted(dates)
    assert by_date.total == len(by_date.faces) == bench.person(person_id).face_count
    middle = dates[len(dates) // 2]
    near = bench.person_faces(person_id, middle + timedelta(seconds=1), 1000)
    gaps = [abs(face.photo_date - (middle + timedelta(seconds=1))) for face in near.faces]
    assert gaps == sorted(gaps)
    assert {face.id for face in near.faces} == {face.id for face in by_date.faces}
    aware = datetime(2010, 1, 1, tzinfo=middle.astimezone().tzinfo)
    assert bench.person_faces(person_id, aware, 3).faces
    limited = bench.person_faces(person_id, None, 2)
    assert len(limited.faces) == 2
    assert limited.total == by_date.total
    with pytest.raises(UnknownIdError):
        bench.person_faces("nobody")


def test_asset_faces_lists_every_face_with_its_person(corpus: Corpus) -> None:
    bench = loaded(corpus)
    faces = corpus.faces
    multi = next(row for row in range(len(faces.assets)) if (faces.face_asset == row).sum() > 1)
    asset = faces.assets[multi]
    result = bench.asset_faces(asset.id)
    expected = {faces.face_ids[row] for row in range(len(faces.face_ids)) if faces.face_asset[row] == multi}
    assert {face.id for face in result.faces} == expected
    assert result.photo_date == asset.local_datetime
    by_name = {person.id: person for person in corpus.assignments.people}
    for face in result.faces:
        owner = corpus.assignments.face_person[face.id]
        assert face.person_id == owner
        if owner is not None:
            assert face.name == by_name[owner].name
            assert face.is_hidden == by_name[owner].is_hidden
        else:
            assert (face.name, face.is_hidden) == (None, False)
    with pytest.raises(UnknownIdError):
        bench.asset_faces("nope")


def test_face_and_has_asset(corpus: Corpus) -> None:
    bench = loaded(corpus)
    faces = corpus.faces
    row = 5
    face = bench.face(faces.face_ids[row])
    assert face.asset_id == faces.assets[int(faces.face_asset[row])].id
    assert face.box == tuple(int(v) for v in faces.boxes[row])
    assert (face.image_width, face.image_height) == tuple(int(v) for v in faces.image_sizes[row])
    assert bench.has_asset(face.asset_id)
    assert not bench.has_asset("nope")
    with pytest.raises(UnknownIdError):
        bench.face("nope")


def test_search_rereads_assignments_after_a_merge(corpus: Corpus) -> None:
    stub = library_stub(corpus)
    bench = Workbench(stub.face_source())
    bench.load()
    anchor = corpus.largest_person[0]
    before = bench.search(anchor, 0.6).result
    person_candidates = [c for c in before.candidates if c.kind == "person" and c.person_id != anchor]
    assert person_candidates
    absorbed = person_candidates[0]
    generation = bench.status().assignment_generation
    client = ImmichClient(URL, KEY, transport=stub.transport())
    client.merge_people([anchor, str(absorbed.person_id)])
    after = bench.search(anchor, 0.6).result
    assert absorbed.person_id not in {c.person_id for c in after.candidates}
    assert after.anchor_faces == before.anchor_faces + absorbed.face_count
    assert bench.status().assignment_generation == generation + 1
    assert bench.status().people == len(corpus.assignments.people) - 1


def test_refresh_rereads_without_searching(corpus: Corpus) -> None:
    stub = library_stub(corpus)
    bench = Workbench(stub.face_source())
    bench.load()
    generation = bench.refresh().assignment_generation
    assert bench.refresh().assignment_generation == generation
    people = bench.people(limit=500).people
    anchor, absorbed = (person.id for person in people[-2:])
    ImmichClient(URL, KEY, transport=stub.transport()).merge_people([anchor, absorbed])
    assert bench.refresh().assignment_generation == generation + 1
    with pytest.raises(UnknownIdError):
        bench.person(absorbed)


def test_search_unknown_anchor_and_bad_cap(corpus: Corpus) -> None:
    bench = loaded(corpus)
    with pytest.raises(UnknownIdError):
        bench.search("nobody", 0.3)
    with pytest.raises(ValueError, match="distance cap"):
        bench.search(corpus.largest_person[0], 0.0)


class RecordingSource:
    """Records every assignment snapshot the workbench reads, in the order it read them."""

    def __init__(self, inner: FaceSource) -> None:
        self.inner = inner
        self.seen: list[AssignmentSnapshot] = []

    def load_faces(self) -> FaceSnapshot:
        return self.inner.load_faces()

    def load_assignments(self) -> AssignmentSnapshot:
        snapshot = self.inner.load_assignments()
        self.seen.append(snapshot)
        return snapshot


def snapshots_by_generation(seen: list[AssignmentSnapshot]) -> dict[int, AssignmentSnapshot]:
    """The generation moves exactly when a read differs from the one before it, and reads are serialized."""
    by_generation = {0: seen[0]}
    generation = 0
    for before, after in itertools.pairwise(seen):
        if after.people != before.people or after.face_person != before.face_person:
            generation += 1
        by_generation[generation] = after
    return by_generation


def test_searches_stay_consistent_while_assignments_change(corpus: Corpus) -> None:
    stub = library_stub(corpus)
    assert stub.library is not None
    source = RecordingSource(stub.face_source())
    bench = Workbench(source)
    bench.load()
    anchors = [corpus.largest_person[i] for i in range(3)]
    pool = [pid for pid, person in stub.library.people.items() if person.name is None]
    client = ImmichClient(URL, KEY, transport=stub.transport())
    results: list[tuple[str, Searched]] = []
    errors: list[BaseException] = []
    merging = threading.Event()
    merging.set()

    def merge() -> None:
        try:
            for step in range(30):
                target = anchors[step % 3] if step % 2 == 0 else pool[2 * step]
                client.merge_people([target, pool[2 * step + 1]])
                time.sleep(0.003)
        except BaseException as error:
            errors.append(error)
        finally:
            merging.clear()

    def search(index: int) -> None:
        try:
            step = 0
            while merging.is_set() or step < 5:
                anchor = anchors[(index + step) % 3]
                step += 1
                try:
                    results.append((anchor, bench.search(anchor, 0.6)))
                except UnknownIdError:
                    continue
        except BaseException as error:
            errors.append(error)

    def refresh() -> None:
        try:
            while merging.is_set():
                bench.refresh()
                bench.people(limit=5)
        except BaseException as error:
            errors.append(error)

    threads = [threading.Thread(target=merge), threading.Thread(target=refresh)]
    threads += [threading.Thread(target=search, args=(index,)) for index in range(3)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join(60)
    assert errors == []
    by_generation = snapshots_by_generation(source.seen)
    assert len(results) > 10
    assert len({searched.assignment_generation for _, searched in results}) > 1
    for anchor, searched in results:
        snapshot = by_generation[searched.assignment_generation]
        holders = Counter(owner for owner in snapshot.face_person.values() if owner is not None)
        assert searched.result.anchor_faces == holders[anchor]
        for candidate in searched.result.candidates:
            if candidate.kind == "person":
                assert candidate.person_id is not None
                assert candidate.person_id in holders
                assert candidate.face_count == holders[candidate.person_id]
            else:
                assert snapshot.face_person[candidate.best_face.id] is None


def test_face_and_asset_lookups_do_not_wait_for_a_search(corpus: Corpus) -> None:
    bench = loaded(corpus)
    face = corpus.faces.face_ids[0]
    asset = corpus.faces.assets[0].id
    answers: list[object] = []
    with bench._lock:  # pyright: ignore[reportPrivateUsage]
        worker = threading.Thread(target=lambda: answers.extend([bench.face(face).id, bench.has_asset(asset)]))
        worker.start()
        worker.join(5)
        assert not worker.is_alive()
    assert answers == [face, True]


def test_assignment_reads_do_wait_for_the_lock(corpus: Corpus) -> None:
    bench = loaded(corpus)
    done = threading.Event()
    with bench._lock:  # pyright: ignore[reportPrivateUsage]
        worker = threading.Thread(target=lambda: (bench.people(), done.set()))
        worker.start()
        assert not done.wait(0.3)
    worker.join(5)
    assert done.is_set()


def test_a_moved_feature_face_is_no_thumbnail(corpus: Corpus) -> None:
    people = list(corpus.assignments.people)
    first, second = people[0], people[1]
    first_faces = [face for face, owner in corpus.assignments.face_person.items() if owner == first.id]
    second_faces = [face for face, owner in corpus.assignments.face_person.items() if owner == second.id]
    # The second person names a face that belongs to the first.
    stale = PersonRecord(second.id, second.name, second.is_hidden, first_faces[0])
    assignments = AssignmentSnapshot([people[0], stale, *people[2:]], corpus.assignments.face_person)
    bench = Workbench(FixtureSource(corpus.faces, assignments))
    bench.load()
    assert bench.person(second.id).thumbnail_face_id == second_faces[0]
    assert bench.person(second.id).thumbnail_face_id != first_faces[0]


class StepSource:
    """Holds the face load until released, and records which loads ran."""

    def __init__(self, inner: FaceSource, release: threading.Event) -> None:
        self.inner, self.release, self.calls = inner, release, []
        self.calls: list[str] = []

    def load_faces(self) -> FaceSnapshot:
        self.calls.append("faces")
        self.release.wait(5)
        return self.inner.load_faces()

    def load_assignments(self) -> AssignmentSnapshot:
        self.calls.append("assignments")
        return self.inner.load_assignments()


def test_cancel_during_a_load_ends_in_the_cancelled_state(corpus: Corpus) -> None:
    release = threading.Event()
    source = StepSource(FixtureSource(corpus.faces, corpus.assignments), release)
    bench = Workbench(source)
    bench.start()
    assert bench.cancel().state == "loading"
    release.set()
    assert bench.wait(10)
    status = bench.status()
    assert (status.state, status.error, status.faces) == ("cancelled", None, 0)
    # The flag is read between steps, so the step after the cancelled one never ran.
    assert source.calls == ["faces"]
    with pytest.raises(NotReady) as caught:
        bench.people()
    assert caught.value.state == "cancelled"


def test_a_cancelled_load_restarts_through_refresh_and_start(corpus: Corpus) -> None:
    release = threading.Event()
    source = StepSource(FixtureSource(corpus.faces, corpus.assignments), release)
    bench = Workbench(source)
    bench.start()
    bench.cancel()
    release.set()
    assert bench.wait(10)
    assert bench.refresh().state == "loading"
    assert bench.wait(10)
    assert bench.status().state == "ready"
    assert bench.status().faces == len(corpus.faces.face_ids)
    # A restart gets a fresh flag, so the earlier cancel does not stop it.
    assert source.calls == ["faces", "faces", "assignments"]


def test_cancel_when_not_loading_is_refused(corpus: Corpus) -> None:
    for bench in (Workbench(None, "no source"), loaded(corpus), Workbench(FailingSource())):
        bench.load()
        state = bench.status().state
        with pytest.raises(NotLoading) as caught:
            bench.cancel()
        assert caught.value.state == state
