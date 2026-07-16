"""Central configuration management for CoreDb.

Loads default values from ``default_config.json`` and exposes a typed
configuration object that can also be loaded from a custom JSON file.
"""

from __future__ import annotations

import json
import math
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

    def __post_init__(self) -> None:
        for name in (
            "use_locking",
            "enable_backups",
            "enable_checksums",
            "auto_recover",
        ):
            if type(getattr(self, name)) is not bool:
                raise ValueError(f"{name} must be a boolean")

        timeout = self.lock_timeout
        if (type(timeout) not in (int, float) or not math.isfinite(timeout)
                or timeout < 0):
            raise ValueError("lock_timeout must be a finite non-negative number")
        object.__setattr__(self, "lock_timeout", float(timeout))

        self._validate_integer("backup_retention", minimum=0)
        self._validate_integer("query_cache_size", minimum=0)
        for name in (
            "dml_max_batch_size",
            "max_database_size_bytes",
            "max_total_rows",
            "max_join_rows",
        ):
            self._validate_integer(name, minimum=1)

    def _validate_integer(self, name: str, *, minimum: int) -> None:
        value = getattr(self, name)
        if type(value) is not int or value < minimum:
            qualifier = "non-negative" if minimum == 0 else "positive"
            raise ValueError(f"{name} must be a {qualifier} integer")

    @classmethod
    def from_dict(cls, config: Dict[str, Any]) -> "CoreDbConfig":
        """Create ``CoreDbConfig`` without truthiness or numeric coercion."""
        if not isinstance(config, dict):
            raise ValueError("configuration must be a JSON object or dictionary")
        required = {
            "lock_timeout",
            "use_locking",
            "enable_backups",
            "backup_retention",
            "enable_checksums",
            "auto_recover",
            "query_cache_size",
            "dml_max_batch_size",
        }
        supported = required | {
            "max_database_size_bytes",
            "max_total_rows",
            "max_join_rows",
        }
        missing = sorted(required - config.keys())
        if missing:
            raise ValueError(
                f"Missing required configuration keys: {', '.join(missing)}"
            )
        unknown = sorted(config.keys() - supported, key=lambda key: str(key))
        if unknown:
            raise ValueError(
                "Unknown configuration keys: "
                + ", ".join(repr(key) for key in unknown)
            )
        return cls(
            lock_timeout=config["lock_timeout"],
            use_locking=config["use_locking"],
            enable_backups=config["enable_backups"],
            backup_retention=config["backup_retention"],
            enable_checksums=config["enable_checksums"],
            auto_recover=config["auto_recover"],
            query_cache_size=config["query_cache_size"],
            dml_max_batch_size=config["dml_max_batch_size"],
            max_database_size_bytes=config.get(
                "max_database_size_bytes", 268435456
            ),
            max_total_rows=config.get("max_total_rows", 1000000),
            max_join_rows=config.get("max_join_rows", 100000),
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
