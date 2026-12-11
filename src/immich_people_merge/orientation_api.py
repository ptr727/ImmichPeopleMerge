"""The `/api/orientation` router, which `api` includes (docs/DESIGN.md section 14, State and Routes).

Every body is a pydantic model, so a request whose content type is not JSON is refused with 422.
No route here needs the face store, so each answers while the store loads.
"""

from collections.abc import Callable
from typing import Annotated, Any, Literal

from fastapi import APIRouter, HTTPException, Query
from pydantic import BaseModel, ConfigDict, Field

from immich_people_merge.immich_client import SMART_SEARCH_MAX
from immich_people_merge.orientation import (
    IMPORT_MAX_ROWS,
    FaceFilter,
    Orientation,
    ReadFailedError,
    Source,
    Status,
    SuspectError,
)


class _Body(BaseModel):
    model_config = ConfigDict(extra="forbid")


class ScanBody(_Body):
    """A scan request; the duplicate scan is the one source that scans."""

    source: Literal["duplicates"]


class SearchBody(_Body):
    """A smart search prompt and how many results to queue at most."""

    prompt: Annotated[str, Field(min_length=1, max_length=1000, pattern=r"\S")]
    limit: Annotated[int, Field(ge=1, le=SMART_SEARCH_MAX)]


class ImportBody(_Body):
    """An external detector's CSV, sent as text in a JSON body."""

    csv: str


class FlagBody(_Body):
    """The asset the user flagged from the workbench."""

    asset_id: str


class AssetIdsBody(_Body):
    """The suspects a dismiss or a restore acts on."""

    asset_ids: Annotated[list[str], Field(min_length=1, max_length=IMPORT_MAX_ROWS)]


def build_router(orientation: Callable[[], Orientation]) -> APIRouter:
    """The suspect routes over the queue `orientation` returns, which raises an HTTP error while unconfigured."""
    router = APIRouter(prefix="/api/orientation")

    def run[T](work: Callable[[Orientation], T]) -> T:
        try:
            return work(orientation())
        except SuspectError as error:
            raise HTTPException(status_code=error.status, detail=error.detail) from error
        except ReadFailedError as error:
            raise HTTPException(status_code=502, detail=str(error)) from error

    @router.get("/suspects")
    def suspects(  # pyright: ignore[reportUnusedFunction]
        source: Source | None = None,
        status: Status | None = None,
        faces: FaceFilter = "any",
        limit: int = Query(100, ge=1, le=500),
        offset: int = Query(0, ge=0),
    ) -> dict[str, Any]:
        return run(lambda queue: queue.page(source, status, faces, limit, offset))

    @router.post("/scan")
    def scan(_body: ScanBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.scan_duplicates())

    @router.post("/search")
    def search(body: SearchBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.search(body.prompt.strip(), body.limit))

    @router.post("/import")
    def import_csv(body: ImportBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.import_csv(body.csv))

    @router.post("/flags")
    def flag(body: FlagBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.flag(body.asset_id))

    @router.post("/dismiss")
    def dismiss(body: AssetIdsBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.dismiss(body.asset_ids))

    @router.post("/restore")
    def restore(body: AssetIdsBody) -> dict[str, Any]:  # pyright: ignore[reportUnusedFunction]
        return run(lambda queue: queue.restore(body.asset_ids))

    return router
