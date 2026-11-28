from copy import deepcopy

import msgpack
import pytest

from coredb import Database
from coredb.exceptions import CorruptionError
from coredb.storage.checksum_manager import ChecksumManager
from coredb.storage.payload_format import (CURRENT_PAYLOAD_VERSION,
                                           CURRENT_SCHEMA_VERSION,
                                           prepare_payload)
from coredb.storage.storage_engine import StorageEngine


def _valid_state() -> dict:
    return {
        "payload_version": CURRENT_PAYLOAD_VERSION,
        "tables": {
            "records": {
                "columns": [
                    {"name": "id", "type": "int", "primary_key": True,
                     "not_null": False, "unique": False},
                    {"name": "email", "type": "str", "primary_key": False,
                     "not_null": True, "unique": True},
                ],
                "rows": [
                    {"id": 1, "email": "one@example.com"},
                    {"id": 2, "email": "two@example.com"},
                ],
            }
        },
        "indexes": {},
        "index_names": {"email_idx": ["records", "email"]},
        "primary_keys": {"records": "id"},
        "migration_history": [],
        "schema_version": CURRENT_SCHEMA_VERSION,
        "revision": 1,
    }


def _invalid_cases() -> list[tuple[str, dict]]:
    cases = []

    def add(name, mutate):
        state = _valid_state()
        mutate(state)
        cases.append((name, state))

    add("table mapping", lambda state: state["tables"].update(records=[]))
    add("empty columns", lambda state: state["tables"]["records"].update(columns=[]))
    add("duplicate columns", lambda state: state["tables"]["records"]["columns"].append(
        deepcopy(state["tables"]["records"]["columns"][0])))
    add("column type", lambda state: state["tables"]["records"]["columns"][0].update(type="json"))
    add("column flag", lambda state: state["tables"]["records"]["columns"][0].update(unique=1))
    add("row mapping", lambda state: state["tables"]["records"]["rows"].append([]))
    add("unknown row column", lambda state: state["tables"]["records"]["rows"][0].update(extra=1))
    add("row value type", lambda state: state["tables"]["records"]["rows"][0].update(id="1"))
    add("null primary key", lambda state: state["tables"]["records"]["rows"][0].update(id=None))
    add("duplicate primary key", lambda state: state["tables"]["records"]["rows"][1].update(id=1))
    add("duplicate unique", lambda state: state["tables"]["records"]["rows"][1].update(email="one@example.com"))
    add("primary mapping", lambda state: state.update(primary_keys={}))
    add("missing index table", lambda state: state.update(index_names={"bad": ["missing", "id"]}))
    add("missing index column", lambda state: state.update(index_names={"bad": ["records", "missing"]}))
    return cases


@pytest.mark.parametrize(("name", "state"), _invalid_cases(), ids=lambda value: value if isinstance(value, str) else None)
def test_rejects_malformed_persisted_invariants(name: str, state: dict) -> None:
    with pytest.raises(CorruptionError):
        prepare_payload(state, f"{name}.db")


def _audit_record() -> dict:
    return {
        "migration_id": "a" * 32,
        "source_version": 0,
        "target_version": CURRENT_PAYLOAD_VERSION,
        "source_revision": 0,
        "target_revision": 1,
        "migrated_at": "2026-07-16T12:00:00+00:00",
        "rollback_backup": "records.db.backup.20260716_120000_000000",
        "rollback_sha256": "b" * 64,
    }


@pytest.mark.parametrize(
    ("name", "mutate"),
    [
        ("non-list history", lambda state: state.update(migration_history={})),
        ("missing audit field", lambda state: state["migration_history"][0].pop(
            "migration_id")),
        ("invalid audit ID", lambda state: state["migration_history"][0].update(
            migration_id="not-a-uuid")),
        ("invalid version edge", lambda state: state["migration_history"][0].update(
            target_version=0)),
        ("invalid revision edge", lambda state: state["migration_history"][0].update(
            target_revision=2)),
        ("non-UTC timestamp", lambda state: state["migration_history"][0].update(
            migrated_at="2026-07-16T12:00:00+01:00")),
        ("rollback path", lambda state: state["migration_history"][0].update(
            rollback_backup="backups/records.db")),
        ("invalid rollback hash", lambda state: state["migration_history"][0].update(
            rollback_sha256="invalid")),
    ],
)
def test_rejects_malformed_migration_audit_manifest(name, mutate) -> None:
    state = _valid_state()
    state["migration_history"] = [_audit_record()]
    mutate(state)

    with pytest.raises(CorruptionError):
        prepare_payload(state, f"{name}.db")


def test_failed_save_validation_leaves_file_and_revision_unchanged(tmp_path) -> None:
    path = tmp_path / "invalid_save.db"
    db = Database(str(path), enable_backups=False)
    db.execute("CREATE TABLE records (id int PRIMARY KEY)")
    original_bytes = path.read_bytes()
    original_revision = db.storage.revision
    db.storage._tables["records"]["rows"].append({"id": "wrong type"})

    with pytest.raises(CorruptionError, match="value type"):
        db.storage.save()

    assert path.read_bytes() == original_bytes
    assert db.storage.revision == original_revision


def test_failed_load_validation_does_not_partially_publish_state(tmp_path) -> None:
    path = tmp_path / "invalid_load.db"
    invalid = _valid_state()
    invalid["tables"]["records"]["rows"][0]["id"] = "wrong type"
    payload = msgpack.packb(invalid, use_bin_type=True)
    path.write_bytes(ChecksumManager().add_checksum_header(payload))
    engine = StorageEngine(str(path), enable_backups=False, auto_recover=False)
    sentinel = {"sentinel": {"columns": [], "rows": []}}
    engine._tables = sentinel

    with pytest.raises(CorruptionError, match="value type"):
        engine.load()

    assert engine._tables is sentinel
