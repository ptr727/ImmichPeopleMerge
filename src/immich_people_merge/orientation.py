"""The Orientation tab's suspect queue and its four sources (docs/DESIGN.md section 14, Suspects).

The queue lives in `state.db`, and every source admits only images an owner-scoped database read confirms.
A suspect's `fixed` and `partner fixed` statuses are read from the asset's live edits and the edit change journal.
"""

import csv
import io
import math
import threading
from collections.abc import Callable, Generator, Mapping, Sequence
from contextlib import AbstractContextManager, contextmanager
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal, Protocol

import numpy as np
import psycopg
from numpy.typing import NDArray
from PIL import Image

from immich_people_merge import state
from immich_people_merge.fingerprint import edits_fingerprint
from immich_people_merge.immich_client import ImageBytes, ImmichError, check_uuid
from immich_people_merge.immich_schema import (
    ASSET_EDITS_SQL,
    ASSET_FACE_COUNTS_SQL,
    DUPLICATE_IMAGES_SQL,
    ORIENTATION_ASSETS_SQL,
    connect_read_only,
)
from immich_people_merge.postgres_source import OwnerLookupError
from immich_people_merge.state import Proposal, Suspect

Source = Literal["duplicates", "import", "search", "flag"]
Status = Literal["pending", "dismissed", "fixed", "partner fixed"]
FaceFilter = Literal["any", "at-most-one", "none"]

SOURCES: tuple[Source, ...] = ("duplicates", "import", "search", "flag")
STATUSES: tuple[Status, ...] = ("pending", "dismissed", "fixed", "partner fixed")
TURNS = (90, 180, 270)
IMPORT_HEADER = ["asset_id", "turn", "confidence"]
IMPORT_MAX_ROWS = 100_000
COMPARE_EDGE = 32
NOT_ADMITTED = (
    "not an image the Orientation tab can turn: it must be the key owner's image, on the timeline, not trashed, "
    "with recorded dimensions, and not a live photo, a GIF, or an SVG"
)

Edits = list[dict[str, Any]]


@dataclass(frozen=True)
class DuplicateImage:
    """One image in an Immich duplicate group, with its recorded size after orientation and edits."""

    asset_id: str
    width: int
    height: int
    duplicate_id: str


class SuspectSession(Protocol):
    """The owner-scoped reads of one database session."""

    def admitted(self, asset_ids: Sequence[str]) -> dict[str, tuple[int, int]]:
        """The images among the ids a source may queue, each with its width and height."""
        ...

    def duplicate_images(self) -> list[DuplicateImage]:
        """Every image a source may queue that sits in a duplicate group, by group."""
        ...

    def edits(self, asset_ids: Sequence[str]) -> dict[str, Edits]:
        """Each asset's edits that has any, as action and parameters, in Immich's sequence order."""
        ...

    def face_counts(self, asset_ids: Sequence[str]) -> dict[str, int]:
        """How many faces that are not deleted each asset holds."""
        ...


class SuspectReads(Protocol):
    """Opens a session of owner-scoped reads; a failure to read raises `ReadFailedError`."""

    def open(self) -> AbstractContextManager[SuspectSession]:
        """Open one session, whose reads all see one snapshot."""
        ...


class ReadFailedError(Exception):
    """Immich's database, or the key's owner, could not be read."""


class OrientationClient(Protocol):
    """The Immich calls the sources make."""

    def smart_search(self, query: str, size: int, search_filter: dict[str, Any] | None = None) -> list[str]:
        """The ids a smart search ranks first."""
        ...

    def asset_image(self, asset_id: str, size: str, edited: bool = False) -> ImageBytes:
        """Fetch an asset image, the edited one when `edited`."""
        ...

    def close(self) -> None:
        """Release resources."""
        ...


class SuspectError(Exception):
    """A request the queue refuses, with the HTTP status that says why."""

    def __init__(self, status: int, detail: str) -> None:
        super().__init__(detail)
        self.status = status
        self.detail = detail


class _PostgresSession:
    def __init__(self, conn: psycopg.Connection, owner: str) -> None:
        self._conn = conn
        self._owner = owner

    def admitted(self, asset_ids: Sequence[str]) -> dict[str, tuple[int, int]]:
        rows = self._conn.execute(ORIENTATION_ASSETS_SQL, (self._owner, list(asset_ids))).fetchall()
        return {str(row[0]): (int(row[1]), int(row[2])) for row in rows}

    def duplicate_images(self) -> list[DuplicateImage]:
        rows = self._conn.execute(DUPLICATE_IMAGES_SQL, (self._owner,)).fetchall()
        return [DuplicateImage(str(row[0]), int(row[1]), int(row[2]), str(row[3])) for row in rows]

    def edits(self, asset_ids: Sequence[str]) -> dict[str, Edits]:
        found: dict[str, Edits] = {}
        for asset_id, action, parameters in self._conn.execute(
            ASSET_EDITS_SQL, (self._owner, list(asset_ids))
        ).fetchall():
            found.setdefault(str(asset_id), []).append({"action": str(action), "parameters": parameters})
        return found

    def face_counts(self, asset_ids: Sequence[str]) -> dict[str, int]:
        rows = self._conn.execute(ASSET_FACE_COUNTS_SQL, (self._owner, list(asset_ids))).fetchall()
        return {str(row[0]): int(row[1]) for row in rows}


class PostgresSuspectReads:
    """The production reads, over a read-only session for the key's owner, resolved once and then kept."""

    def __init__(self, url: str, resolve_owner: Callable[[], str]) -> None:
        self._url = url
        self._resolve = resolve_owner
        self._owner: str | None = None
        self._lock = threading.Lock()

    def _owner_id(self) -> str:
        with self._lock:
            if self._owner is None:
                try:
                    self._owner = check_uuid(self._resolve(), "the owner id")
                except (OwnerLookupError, ValueError) as error:
                    raise ReadFailedError(str(error)) from error
            return self._owner

    @contextmanager
    def open(self) -> Generator[SuspectSession]:
        owner = self._owner_id()
        try:
            with connect_read_only(self._url) as conn:
                yield _PostgresSession(conn, owner)
        except psycopg.Error as error:
            raise ReadFailedError(f"Reading Immich's database failed: {type(error).__name__}") from error


def fixed_assets(applies: Mapping[str, list[tuple[int, Edits]]], edits: Mapping[str, Edits]) -> set[str]:
    """The assets whose live edits equal the after list of one of their landed applies.

    `edits` holds the live edits of every asset in `applies` that has any, and an asset it lacks has none.
    """
    fixed: set[str] = set()
    for asset_id, landed in applies.items():
        live = edits_fingerprint(edits.get(asset_id, []))
        if any(edits_fingerprint(after) == live for _, after in landed):
            fixed.add(asset_id)
    return fixed


def pair_partners(rows: Sequence[Suspect]) -> dict[str, set[str]]:
    """Each asset's pair partners, read from either row's link, so a link written on one side holds for both."""
    partners: dict[str, set[str]] = {}
    for row in rows:
        if row.pair_asset_id is not None:
            partners.setdefault(row.asset_id, set()).add(row.pair_asset_id)
            partners.setdefault(row.pair_asset_id, set()).add(row.asset_id)
    return partners


def shown_status(row: Suspect, fixed: set[str], partners: Mapping[str, set[str]]) -> Status:
    """The status a suspect shows: `fixed` first, then `partner fixed`, then its stored one."""
    if row.asset_id in fixed:
        return "fixed"
    if not fixed.isdisjoint(partners.get(row.asset_id, ())):
        return "partner fixed"
    return "dismissed" if row.status == "dismissed" else "pending"


def rotate_angle(edits: Edits) -> int:
    """The angle of an edit list's rotate edit, 0 where it has none."""
    for edit in edits:
        if edit["action"] == "rotate":
            return int(edit["parameters"]["angle"]) % 360
    return 0


def _gray_square(image: Image.Image) -> NDArray[np.float32]:
    return np.asarray(image.convert("L").resize((COMPARE_EDGE, COMPARE_EDGE), Image.Resampling.BOX), dtype=np.float32)


# Pillow's transposes turn counterclockwise, so a clockwise quarter turn is its 270 degree one.
_CLOCKWISE = {90: Image.Transpose.ROTATE_270, 270: Image.Transpose.ROTATE_90}


def duplicate_turn(copy: Image.Image, other: Image.Image) -> tuple[int, float] | None:
    """The clockwise quarter turn, 90 or 270, under which `copy` best matches `other`, and its confidence.

    Both images are reduced to small gray squares and compared by mean absolute difference.
    The confidence is the worse turn's difference minus the better one's, over the worse one's, from 0 to 1.
    Where both turns differ equally, both zero included as for two uniform images, neither is better.
    That proposes no turn, rather than dividing by zero or guessing.
    """
    target = _gray_square(other)
    differences = {
        turn: float(np.mean(np.abs(_gray_square(copy.transpose(method)) - target)))
        for turn, method in _CLOCKWISE.items()
    }
    better, worse = sorted(differences, key=lambda turn: differences[turn])
    if differences[worse] == differences[better]:
        return None
    return better, (differences[worse] - differences[better]) / differences[worse]


def _decode(image: ImageBytes) -> Image.Image:
    decoded = Image.open(io.BytesIO(image.content))
    decoded.load()
    return decoded


def swapped_pairs(images: Sequence[DuplicateImage]) -> list[tuple[DuplicateImage, DuplicateImage]]:
    """The duplicate groups of exactly two images whose recorded sizes are swapped, neither square.

    The group is counted among the images a source may queue.
    So a video or a trashed copy beside two images still leaves a pair whose link is unambiguous.
    A larger group adds nothing.
    """
    groups: dict[str, list[DuplicateImage]] = {}
    for image in images:
        groups.setdefault(image.duplicate_id, []).append(image)
    pairs: list[tuple[DuplicateImage, DuplicateImage]] = []
    for members in groups.values():
        if len(members) != 2:
            continue
        first, second = members
        if first.width != first.height and (first.width, first.height) == (second.height, second.width):
            pairs.append((first, second))
    return pairs


def _sort_key(row: Suspect) -> tuple[int, int, float, str, str]:
    """By source in `SOURCES` order, then confidence descending with none last, then age.

    So a page is the same on every request.
    """
    confidence = row.confidence
    source_rank = SOURCES.index(row.source) if row.source in SOURCES else len(SOURCES)
    return (source_rank, confidence is None, -(confidence or 0.0), row.created_at, row.asset_id)


def _face_filter_admits(count: int, faces: FaceFilter) -> bool:
    """Whether a face count passes a filter other than `any`."""
    return count == 0 if faces == "none" else count <= 1


def _check_ids(asset_ids: Sequence[str]) -> list[str]:
    try:
        return [check_uuid(asset_id, f"asset id {asset_id!r}") for asset_id in asset_ids]
    except ValueError as error:
        raise SuspectError(422, str(error)) from error


@dataclass(frozen=True)
class _ImportRow:
    line: int
    asset_id: str
    turn: int
    confidence: float | None


def _parse_turn(value: str) -> int | None:
    text = value.strip()
    return int(text) if text in ("90", "180", "270") else None


def _parse_confidence(value: str) -> tuple[bool, float | None]:
    """Whether the value is a valid confidence, and the confidence, None where it is blank."""
    text = value.strip()
    if not text:
        return True, None
    try:
        confidence = float(text)
    except ValueError:
        return False, None
    return math.isfinite(confidence) and 0 <= confidence <= 1, confidence


def parse_import(text: str) -> tuple[list[_ImportRow], list[dict[str, Any]]]:
    """The valid rows of an imported CSV and each rejected row with its reason, checked before any read.

    A missing header or more than `IMPORT_MAX_ROWS` rows refuses the whole import.
    """
    reader = csv.reader(io.StringIO(text), strict=True)
    valid: list[_ImportRow] = []
    rejected: list[dict[str, Any]] = []
    seen: set[str] = set()
    header: list[str] | None = None
    rows = 0
    try:
        for fields in reader:
            if not fields or all(not field.strip() for field in fields):
                continue
            if header is None:
                header = [field.strip().lstrip("\ufeff").strip() for field in fields]
                if header != IMPORT_HEADER:
                    raise SuspectError(422, "The CSV must start with the header asset_id,turn,confidence")
                continue
            rows += 1
            if rows > IMPORT_MAX_ROWS:
                raise SuspectError(422, f"The CSV holds more than {IMPORT_MAX_ROWS:,} rows")
            reason, row = _parse_row(reader.line_num, fields, seen)
            if row is None:
                rejected.append({"line": reader.line_num, "asset_id": fields[0].strip(), "reason": reason})
            else:
                seen.add(row.asset_id)
                valid.append(row)
    except csv.Error as error:
        raise SuspectError(422, f"The CSV cannot be read: {error}") from error
    if header is None:
        raise SuspectError(422, "The CSV must start with the header asset_id,turn,confidence")
    return valid, rejected


def _parse_row(line: int, fields: list[str], seen: set[str]) -> tuple[str, _ImportRow | None]:
    if len(fields) not in (2, 3):
        return "the row must hold asset_id, turn, and an optional confidence", None
    try:
        asset_id = check_uuid(fields[0].strip(), "asset_id")
    except ValueError:
        return "asset_id is not a UUID", None
    if asset_id in seen:
        return "the asset is on an earlier row", None
    turn = _parse_turn(fields[1])
    if turn is None:
        return "turn must be the integer 90, 180, or 270", None
    valid, confidence = _parse_confidence(fields[2] if len(fields) == 3 else "")
    if not valid:
        return "confidence must be a number from 0 to 1", None
    return "", _ImportRow(line, asset_id, turn, confidence)


class Orientation:
    """The queue's routes' work: the listing, the four sources, and dismiss and restore."""

    def __init__(self, config_dir: Path, reads: SuspectReads, client: Callable[[], OrientationClient]) -> None:
        self._config_dir = config_dir
        self._reads = reads
        self._client = client
        self._scan_lock = threading.Lock()

    def _fixed(self, session: SuspectSession, asset_ids: set[str]) -> set[str]:
        applies = {
            asset_id: landed
            for asset_id, landed in state.landed_applies(self._config_dir).items()
            if asset_id in asset_ids
        }
        if not applies:
            return set()
        return fixed_assets(applies, session.edits(sorted(applies)))

    def is_queued_image(self, asset_id: str) -> bool:
        """Whether the asset is in the queue and still an image the owner-scoped read admits, for the asset proxy."""
        try:
            canonical = check_uuid(asset_id, "asset id")
        except ValueError:
            return False
        if not state.is_queued(self._config_dir, canonical):
            return False
        with self._reads.open() as session:
            return canonical in session.admitted([canonical])

    def page(
        self, source: Source | None, status: Status | None, faces: FaceFilter, limit: int, offset: int
    ) -> dict[str, Any]:
        """`{total, counts, suspects}` for the queue's rows whose asset the owner-scoped read still admits."""
        rows = state.suspects(self._config_dir)
        partners = pair_partners(rows)
        with self._reads.open() as session:
            admitted = session.admitted([row.asset_id for row in rows]) if rows else {}
            rows = [row for row in rows if row.asset_id in admitted]
            linked = {row.asset_id for row in rows} | {p for row in rows for p in partners.get(row.asset_id, ())}
            fixed = self._fixed(session, linked)
            shown: dict[str, Status] = {row.asset_id: shown_status(row, fixed, partners) for row in rows}
            counts: dict[str, dict[str, int]] = {
                "source": {name: 0 for name in SOURCES},
                "status": {name: 0 for name in STATUSES},
            }
            for row in rows:
                counts["source"][row.source] = counts["source"].get(row.source, 0) + 1
                counts["status"][shown[row.asset_id]] += 1
            chosen = [
                row
                for row in rows
                if (source is None or row.source == source) and (status is None or shown[row.asset_id] == status)
            ]
            face_counts: dict[str, int] = {}
            if faces != "any" and chosen:
                face_counts = session.face_counts([row.asset_id for row in chosen])
                chosen = [row for row in chosen if _face_filter_admits(face_counts.get(row.asset_id, 0), faces)]
            chosen.sort(key=_sort_key)
            window = chosen[offset : offset + limit]
            ids = [row.asset_id for row in window]
            edits = session.edits(ids) if ids else {}
            if faces == "any" and ids:
                face_counts = session.face_counts(ids)
        return {
            "total": len(chosen),
            "counts": counts,
            "suspects": [
                _suspect_json(row, admitted[row.asset_id], edits.get(row.asset_id, []), face_counts, shown)
                for row in window
            ],
        }

    def scan_duplicates(self) -> dict[str, Any]:
        """Queue both copies of each duplicate pair with swapped sizes, linked, each with the turn that matches."""
        if not self._scan_lock.acquire(blocking=False):
            raise SuspectError(409, "A duplicate scan is already running")
        try:
            return self._scan()
        finally:
            self._scan_lock.release()

    def _scan(self) -> dict[str, Any]:
        mark = state.change_mark(self._config_dir)
        with self._reads.open() as session:
            pairs = swapped_pairs(session.duplicate_images())
            fixed = self._fixed(session, {image.asset_id for pair in pairs for image in pair})
        rows = {row.asset_id: row for row in state.suspects(self._config_dir)}
        proposals: list[Proposal] = []
        unscored = 0
        error: str | None = None
        client = self._client()
        try:
            for first, second in pairs:
                scored: tuple[int, float] | None = None
                if _takes_turn(rows.get(first.asset_id), first.asset_id, fixed) or _takes_turn(
                    rows.get(second.asset_id), second.asset_id, fixed
                ):
                    try:
                        scored = duplicate_turn(
                            _decode(client.asset_image(first.asset_id, "thumbnail", edited=True)),
                            _decode(client.asset_image(second.asset_id, "thumbnail", edited=True)),
                        )
                    except (ImmichError, OSError, ValueError, Image.DecompressionBombError) as failure:
                        unscored += 1
                        error = error or f"{first.asset_id} and {second.asset_id}: {failure}"
                proposals.extend(_pair_proposals(first.asset_id, second.asset_id, scored))
        finally:
            client.close()
        counts = state.add_suspects(self._config_dir, proposals, fixed, mark)
        return {
            "pairs": len(pairs),
            "added": counts.added,
            "updated": counts.updated,
            "kept": counts.kept,
            "unscored": unscored,
            "error": error,
        }

    def search(self, prompt: str, limit: int) -> dict[str, Any]:
        """Queue the images a smart search ranks first, with no proposed turn."""
        mark = state.change_mark(self._config_dir)
        client = self._client()
        try:
            found = client.smart_search(prompt, limit)
        except ImmichError as error:
            raise SuspectError(502, f"Smart search failed: {error}") from error
        finally:
            client.close()
        ranked: dict[str, None] = {}
        for asset_id in found:
            try:
                ranked[check_uuid(asset_id, "asset id")] = None
            except ValueError:
                continue
        ids = list(ranked)
        with self._reads.open() as session:
            admitted = session.admitted(ids) if ids else {}
            fixed = self._fixed(session, set(admitted))
        proposals = [Proposal(asset_id, "search") for asset_id in ids if asset_id in admitted]
        counts = state.add_suspects(self._config_dir, proposals, fixed, mark)
        return {
            "results": len(found),
            "rejected": len(found) - len(proposals),
            "added": counts.added,
            "updated": counts.updated,
            "kept": counts.kept,
        }

    def import_csv(self, text: str) -> dict[str, Any]:
        """Queue an external detector's proposals, each turn made relative to the asset's edited preview."""
        valid, rejected = parse_import(text)
        mark = state.change_mark(self._config_dir)
        ids = [row.asset_id for row in valid]
        with self._reads.open() as session:
            admitted = session.admitted(ids) if ids else {}
            edits = session.edits(sorted(admitted)) if admitted else {}
            fixed = self._fixed(session, set(admitted))
        proposals: list[Proposal] = []
        for row in valid:
            reason, proposal = _imported_proposal(row, row.asset_id in admitted, edits.get(row.asset_id, []))
            if proposal is None:
                rejected.append({"line": row.line, "asset_id": row.asset_id, "reason": reason})
            else:
                proposals.append(proposal)
        rejected.sort(key=lambda entry: int(entry["line"]))
        counts = state.add_suspects(self._config_dir, proposals, fixed, mark)
        return {"added": counts.added, "updated": counts.updated, "kept": counts.kept, "rejected": rejected}

    def flag(self, asset_id: str) -> dict[str, Any]:
        """Queue the asset as the user flagged it from the workbench, with no proposed turn."""
        (canonical,) = _check_ids([asset_id])
        with self._reads.open() as session:
            admitted = session.admitted([canonical])
        if canonical not in admitted:
            raise SuspectError(422, f"{canonical} is {NOT_ADMITTED}")
        added = state.flag_suspect(self._config_dir, canonical, "flag")
        return {"asset_id": canonical, "added": added}

    def dismiss(self, asset_ids: Sequence[str]) -> dict[str, Any]:
        """Dismiss each suspect showing `pending`."""
        return self._set_status(asset_ids, "dismissed")

    def restore(self, asset_ids: Sequence[str]) -> dict[str, Any]:
        """Return each suspect showing `dismissed` to `pending`.

        Dismiss and restore act only on a suspect showing either, never on one showing `fixed` or `partner fixed`.
        """
        return self._set_status(asset_ids, "pending")

    def _set_status(self, asset_ids: Sequence[str], target: Literal["pending", "dismissed"]) -> dict[str, Any]:
        ids = list(dict.fromkeys(_check_ids(asset_ids)))
        mark = state.change_mark(self._config_dir)
        rows = state.suspects(self._config_dir)
        partners = pair_partners(rows)
        by_id = {row.asset_id: row for row in rows}
        wanted = {asset_id for asset_id in ids if asset_id in by_id}
        with self._reads.open() as session:
            fixed = self._fixed(session, wanted | {p for asset_id in wanted for p in partners.get(asset_id, ())})
        shown = {asset_id: shown_status(by_id[asset_id], fixed, partners) for asset_id in wanted}
        blocked = {asset_id for asset_id, status in shown.items() if status not in ("pending", "dismissed")}
        changed = state.set_suspect_status(
            self._config_dir, [asset_id for asset_id in ids if asset_id in wanted], target, blocked, partners, mark
        )
        moved = set(changed)
        return {
            "changed": changed,
            "skipped": [
                {"asset_id": asset_id, "status": shown.get(asset_id)} for asset_id in ids if asset_id not in moved
            ],
        }


def _takes_turn(row: Suspect | None, asset_id: str, fixed: set[str]) -> bool:
    """Whether a source's proposed turn could land on this asset's row, so scoring it is worth an Immich call."""
    if asset_id in fixed:
        return False
    return row is None or (row.status == "pending" and row.proposed_turn is None)


def _pair_proposals(first: str, second: str, scored: tuple[int, float] | None) -> list[Proposal]:
    """Both copies, linked, each with its turn.

    Turning both thumbnails together changes no difference, so the second copy's turn is the first's opposite with
    the same confidence.
    """
    if scored is None:
        return [Proposal(first, "duplicates", second), Proposal(second, "duplicates", first)]
    turn, confidence = scored
    return [
        Proposal(first, "duplicates", second, turn, confidence),
        Proposal(second, "duplicates", first, 360 - turn, confidence),
    ]


def _imported_proposal(row: _ImportRow, admitted: bool, edits: Edits) -> tuple[str, Proposal | None]:
    """An imported row's proposal, its turn made relative to the edited preview, or the reason it is rejected.

    A mirror edit reverses a turn's direction, so an asset carrying one takes no turn and the user picks it on the tab.
    """
    if not admitted:
        return NOT_ADMITTED, None
    if any(edit["action"] == "mirror" for edit in edits):
        return "", Proposal(row.asset_id, "import")
    turn = (row.turn - rotate_angle(edits)) % 360
    if turn == 0:
        return "already upright in its edited preview", None
    return "", Proposal(row.asset_id, "import", None, turn, row.confidence)


def _suspect_json(
    row: Suspect, size: tuple[int, int], edits: Edits, face_counts: Mapping[str, int], shown: Mapping[str, Status]
) -> dict[str, Any]:
    return {
        "asset_id": row.asset_id,
        "width": size[0],
        "height": size[1],
        "edits": edits,
        "edits_fingerprint": edits_fingerprint(edits),
        "face_count": face_counts.get(row.asset_id, 0),
        "source": row.source,
        "pair_asset_id": row.pair_asset_id,
        "proposed_turn": row.proposed_turn,
        "confidence": row.confidence,
        "status": shown[row.asset_id],
        "created_at": row.created_at,
        "updated_at": row.updated_at,
    }
