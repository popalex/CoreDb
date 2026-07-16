"""Verify an installed CoreDb wheel independently of the source checkout."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.resources
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import coredb
from coredb import Database


def main() -> None:
    parser = argparse.ArgumentParser()
    parser.add_argument("--source-root", type=Path, required=True)
    args = parser.parse_args()

    source_root = args.source_root.resolve()
    installed_module = Path(coredb.__file__).resolve()
    if installed_module == source_root or source_root in installed_module.parents:
        raise RuntimeError(
            f"CoreDb imported from source checkout: {installed_module}"
        )

    installed_version = importlib.metadata.version("coredb")
    if installed_version != coredb.__version__:
        raise RuntimeError(
            "Distribution/import version mismatch: "
            f"{installed_version!r} != {coredb.__version__!r}"
        )

    config_resource = importlib.resources.files("coredb").joinpath(
        "default_config.json"
    )
    config = json.loads(config_resource.read_text(encoding="utf-8"))
    if "query_cache_size" not in config:
        raise RuntimeError("Installed default configuration is incomplete")

    with TemporaryDirectory() as directory:
        database_path = Path(directory) / "installed-wheel.db"
        database = Database(str(database_path), enable_backups=False)
        database.execute(
            "CREATE TABLE records (id int PRIMARY KEY, value str)"
        )
        database.execute(
            "INSERT INTO records VALUES (?, ?)",
            (1, "installed wheel"),
        )

        reopened = Database(str(database_path), enable_backups=False)
        if reopened.execute("SELECT * FROM records") != [
            (1, "installed wheel")
        ]:
            raise RuntimeError("Installed-wheel persistence smoke test failed")


if __name__ == "__main__":
    main()
