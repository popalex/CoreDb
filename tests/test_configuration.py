"""Tests for centralized configuration management."""

import json

from coredb.config import (
    DEFAULT_BACKUP_RETENTION,
    DEFAULT_DML_MAX_BATCH_SIZE,
    DEFAULT_LOCK_TIMEOUT,
    DEFAULT_MAX_DATABASE_SIZE_BYTES,
    DEFAULT_MAX_JOIN_ROWS,
    DEFAULT_MAX_TOTAL_ROWS,
    DEFAULT_QUERY_CACHE_SIZE,
)
from coredb.database import Database


def test_database_uses_default_configuration_values(tmp_path):
    """Database should use centralized defaults when no overrides are provided."""
    db_file = tmp_path / "defaults.db"
    db = Database(str(db_file))

    assert db.storage.lock_timeout == DEFAULT_LOCK_TIMEOUT
    assert db.storage.backup_retention == DEFAULT_BACKUP_RETENTION
    assert db.query_cache.stats()["max_size"] == DEFAULT_QUERY_CACHE_SIZE
    assert db.dml_executor.max_batch_size == DEFAULT_DML_MAX_BATCH_SIZE
    assert db.storage.max_database_size_bytes == DEFAULT_MAX_DATABASE_SIZE_BYTES
    assert db.storage.max_total_rows == DEFAULT_MAX_TOTAL_ROWS
    assert db.query_executor.max_join_rows == DEFAULT_MAX_JOIN_ROWS


def test_database_loads_configuration_from_json_file(tmp_path):
    """Database should load configuration values from a JSON config file."""
    db_file = tmp_path / "from_file.db"
    config_file = tmp_path / "coredb_config.json"

    config = {
        "lock_timeout": 12.5,
        "use_locking": True,
        "enable_backups": False,
        "backup_retention": 2,
        "enable_checksums": False,
        "auto_recover": False,
        "query_cache_size": 64,
        "dml_max_batch_size": 1500,
        "max_join_rows": 250,
    }
    config_file.write_text(json.dumps(config), encoding="utf-8")

    db = Database(str(db_file), config=str(config_file))

    assert db.storage.lock_timeout == 12.5
    assert db.storage.enable_backups is False
    assert db.storage.backup_retention == 2
    assert db.storage.enable_checksums is False
    assert db.storage.auto_recover is False
    assert db.query_cache.stats()["max_size"] == 64
    assert db.dml_executor.max_batch_size == 1500
    assert db.query_executor.max_join_rows == 250


def test_explicit_database_arguments_override_config_source(tmp_path):
    """Explicit constructor arguments should take precedence over config source values."""
    db_file = tmp_path / "override.db"
    config_dict = {
        "lock_timeout": 9.0,
        "use_locking": True,
        "enable_backups": False,
        "backup_retention": 1,
        "enable_checksums": False,
        "auto_recover": False,
        "query_cache_size": 10,
        "dml_max_batch_size": 100,
        "max_join_rows": 200,
    }

    db = Database(
        str(db_file),
        config=config_dict,
        backup_retention=7,
        query_cache_size=123,
        dml_max_batch_size=321,
        max_database_size_bytes=4096,
        max_total_rows=17,
        max_join_rows=19,
    )

    # From config source
    assert db.storage.enable_backups is False
    assert db.storage.enable_checksums is False

    # Explicit args override config source
    assert db.storage.backup_retention == 7
    assert db.query_cache.stats()["max_size"] == 123
    assert db.dml_executor.max_batch_size == 321
    assert db.storage.max_database_size_bytes == 4096
    assert db.storage.max_total_rows == 17
    assert db.query_executor.max_join_rows == 19
