"""The only module that knows Immich REST routes."""

from dataclasses import dataclass, field
from typing import Any, cast

import httpx

TIMEOUT = httpx.Timeout(10.0, connect=5.0)


class ImmichError(Exception):
    """A readable failure talking to Immich."""


@dataclass(frozen=True)
class KeyInfo:
    """Permissions of an API key; permissions is None when Immich does not report them."""

    permissions: list[str] | None = field(default=None)


class ImmichClient:
    """Thin read-only Immich client for the status page."""

    def __init__(self, base_url: str, api_key: str | None, transport: httpx.BaseTransport | None = None) -> None:
        headers = {"Accept": "application/json"}
        if api_key:
            headers["x-api-key"] = api_key
        self._http = httpx.Client(base_url=base_url, headers=headers, timeout=TIMEOUT, transport=transport)

    def close(self) -> None:
        """Release the connection pool."""
        self._http.close()

    def _get(self, path: str) -> dict[str, Any]:
        try:
            response = self._http.get(path)
        except httpx.HTTPError as error:
            raise ImmichError(f"Immich is unreachable: {type(error).__name__}") from error
        if response.status_code in (401, 403):
            raise ImmichError(f"Immich rejected the API key (HTTP {response.status_code})")
        if response.status_code != 200:
            raise ImmichError(f"Immich answered HTTP {response.status_code} for {path}")
        try:
            body = response.json()
        except ValueError as error:
            raise ImmichError(f"Immich returned invalid JSON for {path}") from error
        if not isinstance(body, dict):
            raise ImmichError(f"Immich returned an unexpected body for {path}")
        return cast("dict[str, Any]", body)

    def server_version(self) -> str:
        """Return the server version as major.minor.patch."""
        body = self._get("/api/server/version")
        return f"{body.get('major')}.{body.get('minor')}.{body.get('patch')}"

    def my_user(self) -> dict[str, Any]:
        """Return the user that owns the API key."""
        return self._get("/api/users/me")

    def api_key_info(self) -> KeyInfo:
        """Return the key's permissions, or None permissions when the field is absent."""
        body = self._get("/api/api-keys/me")
        raw = body.get("permissions")
        if not isinstance(raw, list):
            return KeyInfo(None)
        return KeyInfo([str(item) for item in cast("list[object]", raw)])
