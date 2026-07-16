"""Version contract for CoreDb's persisted application payload."""

from __future__ import annotations

from collections.abc import Mapping

from ..exceptions import CorruptionError, UnsupportedDatabaseVersionError


LEGACY_PAYLOAD_VERSION = 0
CURRENT_PAYLOAD_VERSION = 1
PAYLOAD_VERSION_FIELD = "payload_version"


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
