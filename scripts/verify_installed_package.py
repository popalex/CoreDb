"""Verify an installed CoreDb wheel independently of the source checkout."""

from __future__ import annotations

import argparse
import importlib.metadata
import importlib.resources
import json
from pathlib import Path
from tempfile import TemporaryDirectory

import coredb
from coredb import Database, DatabaseLockError, TransactionScopeError
from coredb.exceptions import CorruptionError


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
        database = Database(str(database_path), enable_backups=False, lock_timeout=0)
        for name in ("revision", "schema_version"):
            value = getattr(database.storage, name)
            if type(value) is not int:
                raise RuntimeError("Installed-wheel metadata is not an integer")
            try:
                setattr(database.storage, name, value)
            except AttributeError:
                pass
            else:
                raise RuntimeError("Installed-wheel metadata allowed assignment")
        original = database.storage.get_state()
        invalid = {**original, "tables": {"unexpected": {}}, "revision": -1}
        try:
            database.storage.set_state(invalid)
        except CorruptionError:
            pass
        else:
            raise RuntimeError("Installed-wheel staging accepted invalid revision")
        if database.storage.get_state() != original:
            raise RuntimeError("Installed-wheel staging adopted state before validation")
        database.execute(
            "CREATE TABLE records (id int PRIMARY KEY, value str)"
        )
        database.execute(
            "INSERT INTO records VALUES (?, ?)",
            (1, "installed wheel"),
        )

        reopened = Database(str(database_path), enable_backups=False, lock_timeout=0)
        if reopened.execute("SELECT * FROM records") != [
            (1, "installed wheel")
        ]:
            raise RuntimeError("Installed-wheel persistence smoke test failed")

        database.execute("INSERT INTO records VALUES (?, ?)", (2, "refreshed"))
        if reopened.execute("SELECT id FROM records ORDER BY id") != [(1,), (2,)]:
            raise RuntimeError("Installed-wheel snapshot refresh failed")
        with database.transaction():
            database.execute("INSERT INTO records VALUES (?, ?)", (3, "isolated"))
            inspected_stack = database.transactions.transaction_stack
            inspected_stack[0]["modified_tables"]["records"]["rows"].clear()
            inspected_stack.clear()
            try:
                database.transactions.transaction_stack = []
            except AttributeError:
                pass
            else:
                raise RuntimeError("Installed-wheel transaction stack allowed assignment")
            try:
                database.execute("COMMIT")
            except TransactionScopeError as error:
                if error.action != "commit" or error.transaction_depth != 1:
                    raise RuntimeError("Installed-wheel scope error metadata is incorrect") from error
            else:
                raise RuntimeError("Installed-wheel managed scope accepted manual COMMIT")
            try:
                reopened.execute("SELECT * FROM records")
            except DatabaseLockError:
                pass
            else:
                raise RuntimeError("Installed-wheel transaction did not exclude reads")
        if reopened.execute("SELECT id FROM records ORDER BY id") != [(1,), (2,), (3,)]:
            raise RuntimeError("Installed-wheel transaction publication failed")
        snapshot = database.storage.get_state()
        snapshot["tables"]["records"]["rows"][0]["value"] = "snapshot-only"
        if database.execute("SELECT value FROM records WHERE id=1") != [("installed wheel",)]:
            raise RuntimeError("Installed-wheel storage inspection leaked live rows")
        with database.transaction():
            retained = database.transactions.get_current_state()
        retained["tables"]["records"]["rows"].clear()
        if database.execute("SELECT id FROM records ORDER BY id") != [(1,), (2,), (3,)]:
            raise RuntimeError("Installed-wheel transaction inspection leaked live rows")
        collection = database.storage.tables
        collection["records"]["rows"].clear()
        if database.execute("SELECT id FROM records ORDER BY id") != [(1,), (2,), (3,)]:
            raise RuntimeError("Installed-wheel collection property leaked live rows")
        try:
            database.storage.tables = {}
        except AttributeError:
            pass
        else:
            raise RuntimeError("Installed-wheel collection property allowed assignment")
        database.execute("CREATE INDEX idx_value ON records (value)")
        database.execute("INSERT INTO records VALUES (?, ?)", (4, "x'y"))
        if database.select("records", ["id"], where="value='x''y'") != [(4,)]:
            raise RuntimeError("Installed-wheel direct index predicate parsing failed")
        if database.execute("SELECT id FROM records WHERE NOT (id BETWEEN NULL AND 2)") != [(3,), (4,)]:
            raise RuntimeError("Installed-wheel NULL-bound BETWEEN filtering failed")
        database.execute("CREATE TABLE related (id int, value int)")
        database.execute("INSERT INTO related VALUES (4, 7)")
        if database.execute(
            "SELECT records.value, related.value FROM records "
            "INNER JOIN related ON records.id=related.id "
            "WHERE records.value='x''y' AND related.value=7"
        ) != [("x'y", 7)]:
            raise RuntimeError("Installed-wheel qualified JOIN filtering failed")
        database.close()
        reopened.close()


if __name__ == "__main__":
    main()
