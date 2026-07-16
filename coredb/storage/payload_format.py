"""Version contract for CoreDb's persisted application payload."""

from __future__ import annotations

from collections.abc import Mapping
from copy import deepcopy
from datetime import datetime
import math
import re
from typing import Callable

from ..config import DEFAULT_MAX_TOTAL_ROWS
from ..exceptions import (CorruptionError, DatabaseResourceLimitError,
                          UnsupportedDatabaseSchemaVersionError,
                          UnsupportedDatabaseVersionError)
from .resource_limits import validate_positive_limit


LEGACY_PAYLOAD_VERSION = 0
CURRENT_PAYLOAD_VERSION = 3
PAYLOAD_VERSION_FIELD = "payload_version"
CURRENT_SCHEMA_VERSION = 1
SCHEMA_VERSION_FIELD = "schema_version"
PayloadMigration = Callable[[dict], dict]

_MIGRATION_AUDIT_FIELDS = {
    "migration_id",
    "source_version",
    "target_version",
    "source_revision",
    "target_revision",
    "migrated_at",
    "rollback_backup",
    "rollback_sha256",
}
_LOWER_HEX_32 = re.compile(r"[0-9a-f]{32}\Z")
_LOWER_HEX_64 = re.compile(r"[0-9a-f]{64}\Z")


def _migrate_v0_to_v1(state: dict) -> dict:
    """Normalize the legacy unversioned mapping into the v1 payload shape."""
    for field in ("tables", "indexes", "index_names", "primary_keys"):
        state.setdefault(field, {})
    state.setdefault("revision", 0)
    state[PAYLOAD_VERSION_FIELD] = 1
    return state


def _migrate_v1_to_v2(state: dict) -> dict:
    """Add the append-only migration audit manifest introduced in v2."""
    state.setdefault("migration_history", [])
    state[PAYLOAD_VERSION_FIELD] = 2
    return state


def _migrate_v2_to_v3(state: dict) -> dict:
    """Separate logical schema compatibility from payload layout in v3."""
    state.setdefault(SCHEMA_VERSION_FIELD, CURRENT_SCHEMA_VERSION)
    state[PAYLOAD_VERSION_FIELD] = 3
    return state


def _normalize_row_shapes(state: dict) -> None:
    """Represent every omitted schema column as an explicit SQL NULL."""
    tables = state.get("tables")
    if not isinstance(tables, dict):
        return
    for table in tables.values():
        if not isinstance(table, dict):
            continue
        columns = table.get("columns")
        rows = table.get("rows")
        if not isinstance(columns, list) or not isinstance(rows, list):
            continue
        column_names = [
            column.get("name")
            for column in columns
            if isinstance(column, dict) and isinstance(column.get("name"), str)
        ]
        for row in rows:
            if not isinstance(row, dict):
                continue
            for column_name in column_names:
                row.setdefault(column_name, None)


PAYLOAD_MIGRATIONS: dict[int, PayloadMigration] = {
    0: _migrate_v0_to_v1,
    1: _migrate_v1_to_v2,
    2: _migrate_v2_to_v3,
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


def validate_schema_version(state: Mapping, file_path: str) -> int:
    """Return the supported logical schema version for a current payload."""
    version = state.get(SCHEMA_VERSION_FIELD)
    if type(version) is not int or version < 1:
        raise CorruptionError(
            f"Invalid database schema version: {version!r}",
            file_path=file_path,
        )
    if version > CURRENT_SCHEMA_VERSION:
        raise UnsupportedDatabaseSchemaVersionError(
            file_path=file_path,
            found_version=version,
            max_supported_version=CURRENT_SCHEMA_VERSION,
        )
    return version


def prepare_payload(
    state: Mapping,
    file_path: str,
    *,
    max_total_rows: int = DEFAULT_MAX_TOTAL_ROWS,
) -> dict:
    """Migrate and validate a disposable payload candidate in order."""
    max_total_rows = validate_positive_limit(max_total_rows, "max_total_rows")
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

    _normalize_row_shapes(candidate)
    validate_schema_version(candidate, file_path)
    _validate_candidate_shape(candidate, file_path, max_total_rows)
    return candidate


def _validate_candidate_shape(
    state: dict,
    file_path: str,
    max_total_rows: int,
) -> None:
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
    _validate_tables(state, file_path, max_total_rows)
    _validate_primary_keys(state, file_path)
    _validate_index_definitions(state, file_path)
    _validate_migration_history(state, file_path)


def _invalid(message: str, file_path: str) -> None:
    raise CorruptionError(message, file_path=file_path)


def _validate_tables(state: dict, file_path: str, max_total_rows: int) -> None:
    scalar_types = {
        "int": int,
        "float": float,
        "str": str,
        "bool": bool,
    }
    total_rows = 0
    for table_name, table in state["tables"].items():
        if not isinstance(table_name, str) or not table_name:
            _invalid(f"Invalid table name: {table_name!r}", file_path)
        if not isinstance(table, dict):
            _invalid(f"Table {table_name!r} must be a mapping", file_path)
        columns = table.get("columns")
        rows = table.get("rows")
        if not isinstance(columns, list) or not columns:
            _invalid(f"Table {table_name!r} must have a non-empty column list", file_path)
        if not isinstance(rows, list):
            _invalid(f"Table {table_name!r} rows must be a list", file_path)
        total_rows += len(rows)
        if total_rows > max_total_rows:
            raise DatabaseResourceLimitError(
                "total row count", max_total_rows, total_rows, file_path
            )

        metadata = {}
        for column in columns:
            if not isinstance(column, dict):
                _invalid(f"Table {table_name!r} has invalid column metadata", file_path)
            name = column.get("name")
            type_name = column.get("type")
            if not isinstance(name, str) or not name or name in metadata:
                _invalid(f"Table {table_name!r} has invalid or duplicate column {name!r}", file_path)
            if type_name not in scalar_types:
                _invalid(f"Column {table_name}.{name} has unsupported type {type_name!r}", file_path)
            for flag in ("primary_key", "not_null", "unique"):
                if type(column.get(flag)) is not bool:
                    _invalid(f"Column {table_name}.{name} has invalid {flag} flag", file_path)
            metadata[name] = column

        known_columns = set(metadata)
        unique_values = {name: set() for name, column in metadata.items() if column["unique"]}
        primary_values = {name: set() for name, column in metadata.items() if column["primary_key"]}
        if len(primary_values) > 1:
            _invalid(f"Table {table_name!r} defines multiple primary keys", file_path)

        for row_number, row in enumerate(rows):
            if not isinstance(row, dict):
                _invalid(f"Table {table_name!r} row {row_number} must be a mapping", file_path)
            unknown = set(row) - known_columns
            if unknown:
                _invalid(f"Table {table_name!r} row {row_number} has unknown columns {sorted(unknown)!r}", file_path)
            for name, column in metadata.items():
                value = row.get(name)
                if value is None:
                    if column["not_null"] or column["primary_key"]:
                        _invalid(f"Column {table_name}.{name} cannot be NULL", file_path)
                    continue
                expected_type = scalar_types[column["type"]]
                if type(value) is not expected_type:
                    _invalid(
                        f"Column {table_name}.{name} row {row_number} has value type "
                        f"{type(value).__name__!r}, expected {column['type']!r}",
                        file_path,
                    )
                if isinstance(value, float) and not math.isfinite(value):
                    _invalid(
                        f"Column {table_name}.{name} row {row_number} has "
                        "non-finite float value",
                        file_path,
                    )
                if name in unique_values:
                    if value in unique_values[name]:
                        _invalid(f"Column {table_name}.{name} violates UNIQUE", file_path)
                    unique_values[name].add(value)
                if name in primary_values:
                    if value in primary_values[name]:
                        _invalid(f"Column {table_name}.{name} has duplicate primary key", file_path)
                    primary_values[name].add(value)


def _validate_primary_keys(state: dict, file_path: str) -> None:
    metadata_keys = {}
    for table_name, table in state["tables"].items():
        keys = [column["name"] for column in table["columns"] if column["primary_key"]]
        if keys:
            metadata_keys[table_name] = keys[0]
    if state["primary_keys"] != metadata_keys:
        _invalid(
            "Database primary-key mapping does not match table metadata",
            file_path,
        )


def _validate_index_definitions(state: dict, file_path: str) -> None:
    for index_name, definition in state["index_names"].items():
        if not isinstance(index_name, str) or not index_name:
            _invalid(f"Invalid index name: {index_name!r}", file_path)
        if not isinstance(definition, (list, tuple)) or len(definition) != 2:
            _invalid(f"Invalid index definition for {index_name!r}", file_path)
        table_name, column_name = definition
        table = state["tables"].get(table_name)
        if table is None:
            _invalid(f"Index {index_name!r} references missing table {table_name!r}", file_path)
        columns = {column["name"] for column in table["columns"]}
        if column_name not in columns:
            _invalid(
                f"Index {index_name!r} references missing column {table_name}.{column_name}",
                file_path,
            )


def _validate_migration_history(state: dict, file_path: str) -> None:
    history = state.get("migration_history")
    if not isinstance(history, list):
        _invalid("Database migration history must be a list", file_path)

    migration_ids = set()
    previous = None
    for position, record in enumerate(history):
        if not isinstance(record, dict) or set(record) != _MIGRATION_AUDIT_FIELDS:
            _invalid(f"Invalid migration audit record at position {position}", file_path)

        migration_id = record["migration_id"]
        if (not isinstance(migration_id, str)
                or not _LOWER_HEX_32.fullmatch(migration_id)
                or migration_id in migration_ids):
            _invalid(f"Invalid migration ID at position {position}", file_path)
        migration_ids.add(migration_id)

        source_version = record["source_version"]
        target_version = record["target_version"]
        if (type(source_version) is not int
                or type(target_version) is not int
                or source_version < LEGACY_PAYLOAD_VERSION
                or target_version <= source_version
                or target_version > CURRENT_PAYLOAD_VERSION):
            _invalid(f"Invalid migration versions at position {position}", file_path)

        source_revision = record["source_revision"]
        target_revision = record["target_revision"]
        if (type(source_revision) is not int
                or source_revision < 0
                or type(target_revision) is not int
                or target_revision != source_revision + 1):
            _invalid(f"Invalid migration revisions at position {position}", file_path)

        migrated_at = record["migrated_at"]
        try:
            parsed_timestamp = datetime.fromisoformat(migrated_at)
        except (TypeError, ValueError):
            _invalid(f"Invalid migration timestamp at position {position}", file_path)
        utc_offset = parsed_timestamp.utcoffset()
        if utc_offset is None or utc_offset.total_seconds() != 0:
            _invalid(f"Migration timestamp must use UTC at position {position}", file_path)

        rollback_backup = record["rollback_backup"]
        if (not isinstance(rollback_backup, str)
                or not rollback_backup
                or rollback_backup in {".", ".."}
                or "/" in rollback_backup
                or "\\" in rollback_backup):
            _invalid(f"Invalid rollback backup at position {position}", file_path)

        rollback_sha256 = record["rollback_sha256"]
        if (not isinstance(rollback_sha256, str)
                or not _LOWER_HEX_64.fullmatch(rollback_sha256)):
            _invalid(f"Invalid rollback checksum at position {position}", file_path)

        if previous is not None:
            if (source_version != previous["target_version"]
                    or source_revision != previous["target_revision"]):
                _invalid(f"Unlinked migration audit record at position {position}", file_path)
        previous = record

    if previous is not None and previous["target_revision"] > state["revision"]:
        _invalid("Migration history is ahead of the database revision", file_path)
