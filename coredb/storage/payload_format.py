"""Version contract for CoreDb's persisted application payload."""

from __future__ import annotations

from copy import deepcopy
from collections.abc import Mapping
from typing import Callable

from ..exceptions import CorruptionError, UnsupportedDatabaseVersionError


LEGACY_PAYLOAD_VERSION = 0
CURRENT_PAYLOAD_VERSION = 1
PAYLOAD_VERSION_FIELD = "payload_version"
PayloadMigration = Callable[[dict], dict]


def _migrate_v0_to_v1(state: dict) -> dict:
    """Normalize the legacy unversioned mapping into the v1 payload shape."""
    for field in ("tables", "indexes", "index_names", "primary_keys"):
        state.setdefault(field, {})
    state.setdefault("revision", 0)
    state[PAYLOAD_VERSION_FIELD] = 1
    return state


PAYLOAD_MIGRATIONS: dict[int, PayloadMigration] = {
    0: _migrate_v0_to_v1,
}


def validate_payload_version(state: Mapping, file_path: str) -> int:
    """Return a supported payload version without guessing future formats."""
    version = state.get(PAYLOAD_VERSION_FIELD, LEGACY_PAYLOAD_VERSION)
    if type(version) is not int or version < LEGACY_PAYLOAD_VERSION:
        raise CorruptionError(
            f"Invalid database payload version: {version!r}",
            file_path=file_path,
        )
    if version > CURRENT_PAYLOAD_VERSION:
        raise UnsupportedDatabaseVersionError(
            file_path=file_path,
            found_version=version,
            max_supported_version=CURRENT_PAYLOAD_VERSION,
        )
    return version


def prepare_payload(state: Mapping, file_path: str) -> dict:
    """Migrate and validate a disposable payload candidate in order."""
    version = validate_payload_version(state, file_path)
    candidate = deepcopy(dict(state))

    while version < CURRENT_PAYLOAD_VERSION:
        migration = PAYLOAD_MIGRATIONS.get(version)
        if migration is None:
            raise CorruptionError(
                f"No payload migration registered from version {version}",
                file_path=file_path,
            )
        try:
            migrated = migration(candidate)
        except Exception as exc:
            raise CorruptionError(
                f"Payload migration from version {version} failed: {exc}",
                file_path=file_path,
            ) from exc
        if not isinstance(migrated, dict):
            raise CorruptionError(
                f"Payload migration from version {version} returned a non-mapping",
                file_path=file_path,
            )
        candidate = migrated
        next_version = candidate.get(PAYLOAD_VERSION_FIELD)
        if next_version != version + 1:
            raise CorruptionError(
                f"Payload migration from version {version} did not produce "
                f"version {version + 1}",
                file_path=file_path,
            )
        version = next_version

    _validate_candidate_shape(candidate, file_path)
    return candidate


def _validate_candidate_shape(state: dict, file_path: str) -> None:
    for field in ("tables", "indexes", "index_names", "primary_keys"):
        if not isinstance(state.get(field), dict):
            raise CorruptionError(
                f"Database payload field {field!r} must be a mapping",
                file_path=file_path,
            )
    revision = state.get("revision")
    if type(revision) is not int or revision < 0:
        raise CorruptionError(
            f"Invalid database revision: {revision!r}",
            file_path=file_path,
        )
