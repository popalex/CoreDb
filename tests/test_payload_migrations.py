from copy import deepcopy

import pytest

from coredb.exceptions import CorruptionError
from coredb.storage.payload_format import (CURRENT_PAYLOAD_VERSION,
                                           CURRENT_SCHEMA_VERSION,
                                           PAYLOAD_MIGRATIONS,
                                           prepare_payload)


def _legacy_state() -> dict:
    return {
        "tables": {
            "records": {
                "columns": [
                    {
                        "name": "id",
                        "type": "int",
                        "primary_key": False,
                        "not_null": False,
                        "unique": False,
                    }
                ],
                "rows": [],
            }
        },
        "revision": 3,
    }


def test_v0_migration_uses_disposable_copy_and_normalizes_shape() -> None:
    source = _legacy_state()
    original = deepcopy(source)

    migrated = prepare_payload(source, "legacy.db")

    assert source == original
    assert migrated is not source
    assert migrated["tables"] is not source["tables"]
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["revision"] == 3
    assert migrated["indexes"] == {}
    assert migrated["index_names"] == {}
    assert migrated["primary_keys"] == {}
    assert migrated["migration_history"] == []
    assert migrated["schema_version"] == CURRENT_SCHEMA_VERSION


def test_v1_migration_adds_empty_audit_history() -> None:
    source = {
        **_legacy_state(),
        "payload_version": 1,
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
    }

    migrated = prepare_payload(source, "v1.db")

    assert source["payload_version"] == 1
    assert "migration_history" not in source
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["migration_history"] == []
    assert migrated["schema_version"] == CURRENT_SCHEMA_VERSION


def test_v2_migration_adds_logical_schema_version() -> None:
    source = {
        **_legacy_state(),
        "payload_version": 2,
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "migration_history": [],
    }

    migrated = prepare_payload(source, "v2.db")

    assert source["payload_version"] == 2
    assert "schema_version" not in source
    assert migrated["payload_version"] == CURRENT_PAYLOAD_VERSION
    assert migrated["schema_version"] == CURRENT_SCHEMA_VERSION


def test_current_payload_preparation_is_idempotent_and_disposable() -> None:
    current = {
        **_legacy_state(),
        "payload_version": CURRENT_PAYLOAD_VERSION,
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "migration_history": [],
        "schema_version": CURRENT_SCHEMA_VERSION,
    }

    first = prepare_payload(current, "current.db")
    second = prepare_payload(first, "current.db")

    assert first == current
    assert second == first
    assert first is not current
    assert second is not first


def test_failed_migration_cannot_mutate_source_candidate(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    source = _legacy_state()
    original = deepcopy(source)

    def fail_after_mutation(candidate: dict) -> dict:
        candidate["tables"]["partial"] = {"columns": [], "rows": []}
        raise RuntimeError("synthetic migration failure")

    monkeypatch.setitem(PAYLOAD_MIGRATIONS, 0, fail_after_mutation)

    with pytest.raises(CorruptionError, match="synthetic migration failure"):
        prepare_payload(source, "legacy.db")

    assert source == original


def test_migration_must_advance_exactly_one_version(
    monkeypatch: pytest.MonkeyPatch,
) -> None:
    def skip_version(candidate: dict) -> dict:
        candidate["payload_version"] = 2
        return candidate

    monkeypatch.setitem(PAYLOAD_MIGRATIONS, 0, skip_version)

    with pytest.raises(CorruptionError, match="did not produce version 1"):
        prepare_payload(_legacy_state(), "legacy.db")


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("tables", []),
        ("indexes", []),
        ("index_names", []),
        ("primary_keys", []),
        ("revision", -1),
        ("revision", True),
    ],
)
def test_migrated_candidate_shape_is_validated(field: str, value: object) -> None:
    state = {
        "payload_version": CURRENT_PAYLOAD_VERSION,
        "tables": {},
        "indexes": {},
        "index_names": {},
        "primary_keys": {},
        "migration_history": [],
        "schema_version": CURRENT_SCHEMA_VERSION,
        "revision": 0,
    }
    state[field] = value

    with pytest.raises(CorruptionError):
        prepare_payload(state, "invalid.db")
