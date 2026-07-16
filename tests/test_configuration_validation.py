"""Regression coverage for strict centralized configuration validation."""

import json

import pytest

from coredb.config import CoreDbConfig
from coredb.database import Database


def _valid_config(**overrides) -> dict:
    config = {
        "lock_timeout": 30.0,
        "use_locking": True,
        "enable_backups": True,
        "backup_retention": 5,
        "enable_checksums": True,
        "auto_recover": True,
        "query_cache_size": 256,
        "dml_max_batch_size": 4000,
        "max_database_size_bytes": 268435456,
        "max_total_rows": 1000000,
        "max_join_rows": 100000,
    }
    config.update(overrides)
    return config


@pytest.mark.parametrize(
    "field",
    ["use_locking", "enable_backups", "enable_checksums", "auto_recover"],
)
@pytest.mark.parametrize("value", ["false", "true", 0, 1, None])
def test_config_boolean_fields_reject_truthiness_coercion(field, value) -> None:
    with pytest.raises(ValueError, match=field):
        CoreDbConfig.from_dict(_valid_config(**{field: value}))


@pytest.mark.parametrize(
    ("field", "value"),
    [
        ("backup_retention", -1),
        ("backup_retention", True),
        ("query_cache_size", -1),
        ("query_cache_size", 1.5),
        ("dml_max_batch_size", 0),
        ("dml_max_batch_size", "10"),
        ("max_database_size_bytes", 0),
        ("max_total_rows", 1.5),
        ("max_join_rows", False),
    ],
)
def test_config_integer_fields_reject_invalid_types_and_ranges(
    field,
    value,
) -> None:
    with pytest.raises(ValueError, match=field):
        CoreDbConfig.from_dict(_valid_config(**{field: value}))


@pytest.mark.parametrize("value", [-1, True, "5", float("inf"), float("nan")])
def test_config_timeout_requires_a_finite_non_negative_number(value) -> None:
    with pytest.raises(ValueError, match="lock_timeout"):
        CoreDbConfig.from_dict(_valid_config(lock_timeout=value))


def test_non_negative_zero_boundaries_are_supported(tmp_path) -> None:
    config = CoreDbConfig.from_dict(
        _valid_config(lock_timeout=0, backup_retention=0, query_cache_size=0)
    )
    db = Database(str(tmp_path / "zero.db"), config=config)
    db.execute("CREATE TABLE items (id int)")
    db.execute("SELECT id FROM items")

    assert config.lock_timeout == 0.0
    assert db.storage.backup_retention == 0
    assert db.query_cache.stats()["max_size"] == 0
    assert db.query_cache.stats()["size"] == 0


def test_config_dictionary_rejects_missing_and_unknown_keys() -> None:
    missing = _valid_config()
    del missing["lock_timeout"]
    with pytest.raises(ValueError, match="Missing.*lock_timeout"):
        CoreDbConfig.from_dict(missing)

    with pytest.raises(ValueError, match="Unknown.*lock_timout"):
        CoreDbConfig.from_dict(_valid_config(lock_timout=5))


@pytest.mark.parametrize("content", [[], "false", 1, None])
def test_json_config_requires_an_object(tmp_path, content) -> None:
    config_path = tmp_path / "config.json"
    config_path.write_text(json.dumps(content), encoding="utf-8")

    with pytest.raises(ValueError, match="JSON object or dictionary"):
        CoreDbConfig.from_file(str(config_path))


@pytest.mark.parametrize(
    "override",
    [
        {"use_locking": "false"},
        {"enable_backups": 0},
        {"backup_retention": -1},
        {"query_cache_size": 1.5},
        {"dml_max_batch_size": 0},
        {"max_database_size_bytes": "1024"},
        {"max_total_rows": True},
        {"max_join_rows": 0},
        {"lock_timeout": float("inf")},
        {"log_values": "false"},
    ],
)
def test_invalid_explicit_override_fails_before_filesystem_side_effects(
    tmp_path,
    override,
) -> None:
    database_path = tmp_path / "invalid.db"

    with pytest.raises(ValueError):
        Database(str(database_path), **override)

    assert not database_path.exists()
    assert not (tmp_path / "invalid.db.lock").exists()


def test_database_rejects_an_unsupported_config_source_before_open(tmp_path) -> None:
    database_path = tmp_path / "invalid-source.db"

    with pytest.raises(TypeError, match="config must be"):
        Database(str(database_path), config=object())

    assert not database_path.exists()
    assert not (tmp_path / "invalid-source.db.lock").exists()
