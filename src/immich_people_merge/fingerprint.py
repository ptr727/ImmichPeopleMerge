"""The stable hash a write's confirmation compares, so it can prove nothing changed since its preview."""

import hashlib
import json
from collections.abc import Iterable, Mapping
from typing import Any


def fingerprint(document: object) -> str:
    """A stable hash of a JSON document, the same whatever order its object keys arrive in."""
    return hashlib.sha256(json.dumps(document, sort_keys=True).encode("utf-8")).hexdigest()


def edits_fingerprint(edits: Iterable[Mapping[str, Any]]) -> str:
    """The fingerprint of one asset's edit list, given in Immich's `sequence` order.

    Each edit enters it as its action and parameters only.
    So a list read from `asset_edit` and Immich's answer for the same list give the same fingerprint.
    Only Immich's answer carries each edit's id.
    """
    return fingerprint([{"action": edit["action"], "parameters": edit["parameters"]} for edit in edits])
