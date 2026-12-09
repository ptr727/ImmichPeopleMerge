"""A face source that reads a real Immich database, for the Tier 2 suite.

It is the test-side stand-in until the tool's own Postgres source exists, and it reads with the same filter
Immich applies to its own person face counts (docs/DESIGN.md section 5, Database Reads).
"""

from datetime import datetime
from typing import Any, cast

import numpy as np
import psycopg

from immich_people_merge.face_store import AssetRecord, AssignmentSnapshot, FaceSnapshot, PersonRecord

FACES_SQL = """
SELECT f.id::text, f."assetId"::text, fs.embedding::real[],
       f."boundingBoxX1", f."boundingBoxY1", f."boundingBoxX2", f."boundingBoxY2",
       f."imageWidth", f."imageHeight", a."localDateTime"
FROM asset_face f
JOIN asset a ON a.id = f."assetId"
JOIN face_search fs ON fs."faceId" = f.id
WHERE f."deletedAt" IS NULL AND f."isVisible" IS TRUE AND a.visibility = 'timeline' AND a."deletedAt" IS NULL
ORDER BY f.id
"""

PEOPLE_SQL = 'SELECT "personGroupId"::text, name, "isHidden", "faceAssetId"::text FROM person ORDER BY "personGroupId"'

ASSIGNMENTS_SQL = """
SELECT f.id::text, f."personGroupId"::text
FROM asset_face f JOIN asset a ON a.id = f."assetId"
WHERE f."deletedAt" IS NULL AND f."isVisible" IS TRUE AND a.visibility = 'timeline' AND a."deletedAt" IS NULL
"""


class SqlFaceSource:
    """Implements `FaceSource` over a database URL, opening a connection per load."""

    def __init__(self, url: str) -> None:
        self._url = url

    def load_faces(self) -> FaceSnapshot:
        with psycopg.connect(self._url) as conn, conn.cursor() as cur:
            cur.execute(FACES_SQL)
            rows = cast("list[tuple[Any, ...]]", cur.fetchall())
        assets: list[AssetRecord] = []
        asset_row: dict[str, int] = {}
        face_asset: list[int] = []
        for row in rows:
            asset_id = str(row[1])
            if asset_id not in asset_row:
                asset_row[asset_id] = len(assets)
                assets.append(AssetRecord(asset_id, cast("datetime", row[9])))
            face_asset.append(asset_row[asset_id])
        return FaceSnapshot(
            face_ids=[str(row[0]) for row in rows],
            embeddings=np.array([row[2] for row in rows], dtype=np.float32),
            face_asset=np.array(face_asset, dtype=np.int32),
            boxes=np.array([row[3:7] for row in rows], dtype=np.int32),
            image_sizes=np.array([row[7:9] for row in rows], dtype=np.int32),
            assets=assets,
        )

    def load_assignments(self) -> AssignmentSnapshot:
        with psycopg.connect(self._url) as conn, conn.cursor() as cur:
            cur.execute(PEOPLE_SQL)
            people = [
                PersonRecord(str(row[0]), cast("str | None", row[1]) or None, bool(row[2]), cast("str | None", row[3]))
                for row in cur.fetchall()
            ]
            cur.execute(ASSIGNMENTS_SQL)
            face_person = {str(face): (None if person is None else str(person)) for face, person in cur.fetchall()}
        return AssignmentSnapshot(people=people, face_person=face_person)
