"""Environment, secrets, and live tool settings."""

import contextlib
import json
import os
import tempfile
import threading
from collections.abc import Mapping
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Literal

from pydantic import BaseModel, ConfigDict, Field


def read_secret(env: Mapping[str, str], name: str) -> str | None:
    """Return a secret from NAME_FILE or NAME; the file wins, and a missing secret is None."""
    file_path = env.get(f"{name}_FILE", "").strip()
    if file_path:
        try:
            value = Path(file_path).read_text(encoding="utf-8").strip()
        except OSError:
            value = ""
        if value:
            return value
    plain = env.get(name, "").strip()
    return plain or None


@dataclass(frozen=True)
class Environment:
    """Process configuration read from environment variables."""

    immich_url: str | None
    immich_external_url: str | None
    api_key: str | None
    admin_api_key: str | None
    database_url: str | None
    config_dir: Path
    cache_dir: Path
    port: int
    static_dir: Path

    def __repr__(self) -> str:
        """Hide secret values from any log line or traceback."""
        return (
            f"Environment(immich_url={self.immich_url!r}, config_dir={self.config_dir!r}, "
            f"api_key={'set' if self.api_key else 'unset'}, "
            f"admin_api_key={'set' if self.admin_api_key else 'unset'}, "
            f"database_url={'set' if self.database_url else 'unset'})"
        )


def _clean_url(value: str | None) -> str | None:
    if value is None:
        return None
    cleaned = value.strip().rstrip("/")
    return cleaned or None


def load_environment(env: Mapping[str, str] | None = None) -> Environment:
    """Read the environment; never raises for a missing value."""
    source = os.environ if env is None else env
    try:
        port = int(source.get("PEOPLEMERGE_PORT", "8080").strip())
    except ValueError:
        port = 8080
    return Environment(
        immich_url=_clean_url(source.get("IMMICH_URL")),
        immich_external_url=_clean_url(source.get("IMMICH_EXTERNAL_URL")),
        api_key=read_secret(source, "IMMICH_API_KEY"),
        admin_api_key=read_secret(source, "IMMICH_ADMIN_API_KEY"),
        database_url=read_secret(source, "DATABASE_URL"),
        config_dir=Path(source.get("PEOPLEMERGE_CONFIG_DIR", "/config")),
        cache_dir=Path(source.get("PEOPLEMERGE_CACHE_DIR", "/cache")),
        port=port,
        static_dir=Path(source.get("PEOPLEMERGE_STATIC_DIR", "/app/static")),
    )


class Settings(BaseModel):
    """Tool settings persisted in settings.json."""

    model_config = ConfigDict(extra="forbid")

    schema_version: int = 1
    # A cosine distance between L2-normalized vectors lies in [0, 2].
    default_distance_cap: float = Field(default=0.6, gt=0, le=2)
    merge_chunk_size: int = Field(default=50, ge=1, le=500)
    dry_run: bool = True
    theme: Literal["dark", "light"] = "dark"
    allow_immich_config_writes: bool = False


def write_settings(path: Path, settings: Settings) -> None:
    """Write settings atomically so a reader never sees a partial file."""
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp_name = tempfile.mkstemp(dir=path.parent, prefix=".settings-", suffix=".tmp")
    try:
        with os.fdopen(fd, "w", encoding="utf-8") as handle:
            handle.write(settings.model_dump_json(indent=2) + "\n")
            handle.flush()
            os.fsync(handle.fileno())
        Path(temp_name).replace(path)
    except BaseException:
        with contextlib.suppress(OSError):
            Path(temp_name).unlink()
        raise


class SettingsStore:
    """Settings that are re-read whenever the file's mtime changes."""

    def __init__(self, config_dir: Path) -> None:
        self.path = config_dir / "settings.json"
        self._lock = threading.Lock()
        self._mtime_ns: int | None = None
        self._settings = Settings()

    def _load(self) -> Settings:
        if not self.path.exists():
            self._settings = Settings()
            write_settings(self.path, self._settings)
            self._mtime_ns = self.path.stat().st_mtime_ns
            return self._settings
        mtime_ns = self.path.stat().st_mtime_ns
        if mtime_ns != self._mtime_ns:
            # An unreadable file keeps the last good settings rather than crashing a poll.
            with contextlib.suppress(OSError, ValueError):
                self._settings = Settings.model_validate(json.loads(self.path.read_text(encoding="utf-8")))
            self._mtime_ns = mtime_ns
        return self._settings

    def get(self) -> Settings:
        """Return current settings, creating the file with defaults when absent."""
        with self._lock:
            return self._load()

    def update(self, changes: dict[str, Any]) -> tuple[Settings, Settings]:
        """Apply a partial change and return (before, after); raises pydantic.ValidationError when invalid."""
        with self._lock:
            before = self._load()
            # schema_version describes the file layout, so a caller never sets it.
            after = Settings.model_validate({**before.model_dump(), **changes, "schema_version": before.schema_version})
            write_settings(self.path, after)
            self._settings = after
            self._mtime_ns = self.path.stat().st_mtime_ns
            return before, after
