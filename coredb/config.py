"""Central configuration management for CoreDb.

Loads default values from ``default_config.json`` and exposes a typed
configuration object that can also be loaded from a custom JSON file.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from pathlib import Path
from typing import Any, Dict


@dataclass(frozen=True)
class CoreDbConfig:
    """Typed CoreDb configuration values."""

    lock_timeout: float
    use_locking: bool
    enable_backups: bool
    backup_retention: int
    enable_checksums: bool
    auto_recover: bool
    query_cache_size: int
    dml_max_batch_size: int
    max_database_size_bytes: int = 268435456
    max_total_rows: int = 1000000
    max_join_rows: int = 100000

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "CoreDbConfig":
        """Create ``CoreDbConfig`` from a dictionary."""
        return cls(
            lock_timeout=float(config["lock_timeout"]),
            use_locking=bool(config["use_locking"]),
            enable_backups=bool(config["enable_backups"]),
            backup_retention=int(config["backup_retention"]),
            enable_checksums=bool(config["enable_checksums"]),
            auto_recover=bool(config["auto_recover"]),
            query_cache_size=int(config["query_cache_size"]),
            dml_max_batch_size=int(config["dml_max_batch_size"]),
            max_database_size_bytes=int(
                config.get("max_database_size_bytes", 268435456)
            ),
            max_total_rows=int(config.get("max_total_rows", 1000000)),
            max_join_rows=int(config.get("max_join_rows", 100000)),
        )

    @classmethod
    def from_file(cls, config_file: str) -> "CoreDbConfig":
        """Load config values from a JSON configuration file."""
        with open(config_file, "r", encoding="utf-8") as f:
            raw = json.load(f)
        return cls.from_dict(raw)


def _load_default_config() -> CoreDbConfig:
    """Load the built-in default CoreDb configuration."""
    default_path = Path(__file__).with_name("default_config.json")
    with default_path.open("r", encoding="utf-8") as f:
        raw = json.load(f)
    return CoreDbConfig.from_dict(raw)


DEFAULT_CONFIG = _load_default_config()

# Convenience constants for constructor defaults in individual components.
DEFAULT_LOCK_TIMEOUT = DEFAULT_CONFIG.lock_timeout
DEFAULT_USE_LOCKING = DEFAULT_CONFIG.use_locking
DEFAULT_ENABLE_BACKUPS = DEFAULT_CONFIG.enable_backups
DEFAULT_BACKUP_RETENTION = DEFAULT_CONFIG.backup_retention
DEFAULT_ENABLE_CHECKSUMS = DEFAULT_CONFIG.enable_checksums
DEFAULT_AUTO_RECOVER = DEFAULT_CONFIG.auto_recover
DEFAULT_QUERY_CACHE_SIZE = DEFAULT_CONFIG.query_cache_size
DEFAULT_DML_MAX_BATCH_SIZE = DEFAULT_CONFIG.dml_max_batch_size
DEFAULT_MAX_DATABASE_SIZE_BYTES = DEFAULT_CONFIG.max_database_size_bytes
DEFAULT_MAX_TOTAL_ROWS = DEFAULT_CONFIG.max_total_rows
DEFAULT_MAX_JOIN_ROWS = DEFAULT_CONFIG.max_join_rows
