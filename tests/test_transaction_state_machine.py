"""Compare generated transaction histories with an independent row model."""

from collections import Counter
from copy import deepcopy
from dataclasses import dataclass, field
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import settings, strategies as st
from hypothesis.configuration import set_hypothesis_home_dir
from hypothesis.stateful import (
    RuleBasedStateMachine,
    invariant,
    precondition,
    rule,
    run_state_machine_as_test,
)

from coredb import (
    ActiveTransactionError,
    Database,
    TransactionResult,
    TransactionScopeError,
)
from coredb.exceptions import IntegrityError, InvalidSQLStatementError


TABLES = ("records0", "records1", "records2")
INDEXES = ("idx0", "idx1", "idx2", "idx3")
COLUMNS = ("id", "label", "required", "note")
IDS = st.sampled_from((-2, -1, 0, 1, 2, 3, 4, None))
TEXT = st.sampled_from(("", "a", "b", "NULL", "x'y", None))
ROWS = st.tuples(IDS, TEXT, TEXT, TEXT)


@dataclass
class Table:
    primary_key: bool = False
    rows: list = field(default_factory=list)


@dataclass
class Catalog:
    tables: dict = field(default_factory=dict)
    indexes: dict = field(default_factory=dict)


@dataclass
class Scope:
    before: Catalog
    context: object = None


class AbortScope(Exception):
    """Supply a body exception when exiting a generated managed scope."""


def _constraint_errors(table):
    errors = set()
    if any(row[2] is None for row in table.rows):
        errors.add(InvalidSQLStatementError)
    labels = [row[1] for row in table.rows if row[1] is not None]
    if len(labels) != len(set(labels)):
        errors.add(IntegrityError)
    if table.primary_key:
        keys = [row[0] for row in table.rows]
        if None in keys or len(keys) != len(set(keys)):
            errors.add(IntegrityError)
    return errors


def _open(path):
    return Database(
        str(path), enable_backups=False, auto_recover=False, lock_timeout=0,
    )


class TransactionMachine(RuleBasedStateMachine):
    def __init__(self, tmp_path):
        super().__init__()
        self.directory = TemporaryDirectory(prefix="history-", dir=tmp_path)
        self.path = Path(self.directory.name) / "transactions.db"
        self.db = _open(self.path)
        self.current = Catalog()
        self.committed = Catalog()
        self.committed_bytes = None
        self.scopes = []
        self._create_table(TABLES[0], primary_key=False, guarded=False)

    def _accept(self, candidate):
        self.current = candidate
        if not self.scopes:
            self.committed = deepcopy(candidate)
            self.committed_bytes = self.path.read_bytes()

    def _mutation(self, candidate, operation, errors=(), *, unchanged=False, **attributes):
        before = self.path.read_bytes() if errors or unchanged else None
        if errors:
            with pytest.raises(tuple(sorted(errors, key=lambda error: error.__name__))):
                operation()
            assert self.path.read_bytes() == before
            return
        result = operation()
        if unchanged:
            assert self.path.read_bytes() == before
        self._accept(candidate)
        for name, expected in attributes.items():
            assert getattr(result, name) == expected

    def _table(self, data, *, room=False):
        names = sorted(
            name for name, table in self.current.tables.items()
            if not room or len(table.rows) < 8
        )
        return data.draw(st.sampled_from(names), label="table")

    def _create_table(self, name, primary_key, guarded):
        candidate = deepcopy(self.current)
        exists = name in candidate.tables
        errors = {InvalidSQLStatementError} if exists and not guarded else set()
        if not exists:
            candidate.tables[name] = Table(primary_key=primary_key)
            candidate.indexes[f"{name}_label_unique_idx"] = (name, "label")
        guard = "IF NOT EXISTS " if guarded else ""
        key = " PRIMARY KEY" if primary_key else ""
        self._mutation(
            candidate,
            lambda: self.db.execute(
                f"CREATE TABLE {guard}{name} "
                f"(id int{key}, label str UNIQUE, required str NOT NULL, note str)"
            ),
            errors,
            unchanged=exists and guarded,
            created=not exists,
        )

    @rule(name=st.sampled_from(TABLES), primary_key=st.booleans(), guarded=st.booleans())
    def create_table(self, name, primary_key, guarded):
        self._create_table(name, primary_key, guarded)

    @rule(name=st.sampled_from(TABLES), guarded=st.booleans())
    def drop_table(self, name, guarded):
        candidate = deepcopy(self.current)
        exists = name in candidate.tables
        errors = {InvalidSQLStatementError} if not exists and not guarded else set()
        candidate.tables.pop(name, None)
        candidate.indexes = {
            index: target for index, target in candidate.indexes.items()
            if target[0] != name
        }
        guard = "IF EXISTS " if guarded else ""
        self._mutation(
            candidate, lambda: self.db.execute(f"DROP TABLE {guard}{name}"),
            errors, unchanged=not exists and guarded, dropped=exists,
        )

    @precondition(lambda self: bool(self.current.tables))
    @rule(data=st.data(), column=st.sampled_from(("id", "missing")))
    def promote_primary_key(self, data, column):
        name = self._table(data)
        candidate = deepcopy(self.current)
        table = candidate.tables[name]
        if column == "missing" or table.primary_key:
            errors = {InvalidSQLStatementError}
        else:
            table.primary_key = True
            errors = _constraint_errors(table)
        self._mutation(
            candidate, lambda: self.db.create_primary_key(name, column), errors,
        )

    @rule(
        name=st.sampled_from(INDEXES), table=st.sampled_from(TABLES),
        column=st.sampled_from((*COLUMNS, "missing")), guarded=st.booleans(),
    )
    def create_index(self, name, table, column, guarded):
        candidate = deepcopy(self.current)
        target = (table, column)
        exact = candidate.indexes.get(name) == target
        errors = set()
        if not (exact and guarded):
            if (table not in candidate.tables or column not in COLUMNS
                    or name in candidate.indexes or target in candidate.indexes.values()):
                errors.add(InvalidSQLStatementError)
            else:
                candidate.indexes[name] = target
        guard = "IF NOT EXISTS " if guarded else ""
        self._mutation(
            candidate,
            lambda: self.db.execute(f"CREATE INDEX {guard}{name} ON {table} ({column})"),
            errors, unchanged=exact and guarded, created=not exact,
        )

    @rule(data=st.data(), table=st.sampled_from(TABLES), guarded=st.booleans())
    def drop_index(self, data, table, guarded):
        names = sorted(set(INDEXES) | set(self.current.indexes))
        name = data.draw(st.sampled_from(names), label="index")
        candidate = deepcopy(self.current)
        target = candidate.indexes.get(name)
        errors = set()
        if target is None:
            if not guarded:
                errors.add(InvalidSQLStatementError)
        elif target[0] != table:
            errors.add(InvalidSQLStatementError)
        else:
            del candidate.indexes[name]
        guard = "IF EXISTS " if guarded else ""
        self._mutation(
            candidate, lambda: self.db.execute(f"DROP INDEX {guard}{name} ON {table}"),
            errors, unchanged=target is None and guarded, dropped=target is not None,
        )

    @precondition(lambda self: any(len(table.rows) < 8 for table in self.current.tables.values()))
    @rule(data=st.data(), omitted=st.sampled_from(((), (3,), (1, 3))))
    def insert(self, data, omitted):
        name = self._table(data, room=True)
        room = 8 - len(self.current.tables[name].rows)
        rows = data.draw(st.lists(ROWS, min_size=1, max_size=min(2, room)), label="rows")
        rows = [tuple(None if index in omitted else value for index, value in enumerate(row))
                for row in rows]
        included = [index for index in range(len(COLUMNS)) if index not in omitted]
        columns = ", ".join(COLUMNS[index] for index in included)
        placeholders = "(" + ", ".join("?" for _ in included) + ")"
        values = ", ".join(placeholders for _ in rows)
        parameters = tuple(row[index] for row in rows for index in included)
        candidate = deepcopy(self.current)
        candidate.tables[name].rows.extend(rows)
        self._mutation(
            candidate,
            lambda: self.db.execute(
                f"INSERT INTO {name} ({columns}) VALUES {values}", parameters,
            ),
            _constraint_errors(candidate.tables[name]), rows_affected=len(rows),
        )

    @staticmethod
    def _predicate(key, whole_table):
        if whole_table:
            return "", (), lambda row: True
        if key is None:
            return " WHERE id IS NULL", (), lambda row: row[0] is None
        return " WHERE id = ?", (key,), lambda row: row[0] == key

    @precondition(lambda self: bool(self.current.tables))
    @rule(data=st.data(), key=IDS, whole_table=st.booleans(), column=st.sampled_from(COLUMNS))
    def update(self, data, key, whole_table, column):
        name = self._table(data)
        value = data.draw(IDS if column == "id" else TEXT, label="value")
        where, parameters, matches = self._predicate(key, whole_table)
        position = COLUMNS.index(column)
        candidate = deepcopy(self.current)
        matched = changed = 0
        rows = []
        for row in candidate.tables[name].rows:
            if matches(row):
                matched += 1
                updated = tuple(value if index == position else old
                                for index, old in enumerate(row))
                changed += updated != row
                rows.append(updated)
            else:
                rows.append(row)
        candidate.tables[name].rows = rows
        self._mutation(
            candidate,
            lambda: self.db.execute(
                f"UPDATE {name} SET {column} = ?{where}", (value, *parameters),
            ),
            _constraint_errors(candidate.tables[name]),
            rows_matched=matched, rows_affected=changed,
        )

    @precondition(lambda self: bool(self.current.tables))
    @rule(data=st.data(), key=IDS, whole_table=st.booleans())
    def delete(self, data, key, whole_table):
        name = self._table(data)
        where, parameters, matches = self._predicate(key, whole_table)
        candidate = deepcopy(self.current)
        before = candidate.tables[name].rows
        after = [row for row in before if not matches(row)]
        candidate.tables[name].rows = after
        self._mutation(
            candidate,
            lambda: self.db.execute(f"DELETE FROM {name}{where}", parameters),
            rows_affected=len(before) - len(after),
        )

    def _manual(self, action, sql):
        if sql:
            return self.db.execute("BEGIN TRANSACTION" if action == "begin" else action.upper())
        return getattr(self.db, f"{action}_transaction")()

    def _managed(self):
        return any(scope.context is not None for scope in self.scopes)

    def _reject_manual(self, action, sql):
        with pytest.raises(TransactionScopeError) as caught:
            self._manual(action, sql)
        assert caught.value.action == action
        assert caught.value.transaction_depth == len(self.scopes)

    def _transaction_result(self, result, action):
        assert isinstance(result, TransactionResult)
        assert result.action == action
        assert result.success is True
        assert result.transaction_depth == len(self.scopes)

    @precondition(lambda self: len(self.scopes) < 3)
    @rule(sql=st.booleans())
    def begin_manual(self, sql):
        if self._managed():
            self._reject_manual("begin", sql)
            return
        result = self._manual("begin", sql)
        self.scopes.append(Scope(deepcopy(self.current)))
        self._transaction_result(result, "begin")

    def _finish(self, rollback):
        scope = self.scopes.pop()
        if rollback:
            self.current = scope.before
        if not self.scopes:
            if rollback:
                assert self.path.read_bytes() == self.committed_bytes
            else:
                self.committed_bytes = self.path.read_bytes()
            self.committed = deepcopy(self.current)

    @rule(action=st.sampled_from(("commit", "rollback")), sql=st.booleans())
    def finish_manual(self, action, sql):
        if self._managed():
            self._reject_manual(action, sql)
        elif not self.scopes:
            with pytest.raises(InvalidSQLStatementError):
                self._manual(action, sql)
        else:
            result = self._manual(action, sql)
            self._finish(rollback=action == "rollback")
            self._transaction_result(result, action)

    @precondition(lambda self: len(self.scopes) < 3)
    @rule()
    def begin_managed(self):
        context = self.db.transaction()
        active = context.__enter__()
        self.scopes.append(Scope(deepcopy(self.current), context))
        assert active is self.db

    def _exit_managed(self, rollback):
        context = self.scopes[-1].context
        if rollback:
            error = AbortScope("abort generated scope")
            suppressed = context.__exit__(type(error), error, None)
        else:
            suppressed = context.__exit__(None, None, None)
        self._finish(rollback)
        assert not suppressed

    @precondition(lambda self: bool(self.scopes) and self.scopes[-1].context is not None)
    @rule(rollback=st.booleans())
    def finish_managed(self, rollback):
        self._exit_managed(rollback)

    @rule()
    def close_or_reopen(self):
        if self.scopes:
            with pytest.raises(ActiveTransactionError) as caught:
                self.db.close()
            assert caught.value.transaction_depth == len(self.scopes)
        else:
            self.db.close()
            self.db = _open(self.path)
            self._assert_matches(self.db, self.committed)

    @staticmethod
    def _assert_matches(db, model):
        assert sorted(db.tables()) == sorted(model.tables)
        assert sorted(db.index_names()) == sorted(model.indexes)
        for name, table in sorted(model.tables.items()):
            result = db.execute(f"SELECT * FROM {name}")
            assert result.columns == list(COLUMNS)
            assert Counter(result.fetchall()) == Counter(table.rows)
            assert db.primary_key(name) == ("id" if table.primary_key else None)
            indexed = sorted(column for owner, column in model.indexes.values() if owner == name)
            assert sorted(db.indexes(name)) == indexed
            for column in indexed:
                position = COLUMNS.index(column)
                present = next((row[position] for row in table.rows
                                if row[position] is not None), None)
                missing = 99 if column == "id" else "__absent__"
                for value in dict.fromkeys((present, missing, None)):
                    if value is None:
                        where, parameters = f"{column} IS NULL", ()
                    else:
                        where, parameters = f"{column} = ?", (value,)
                    expected = [row for row in table.rows if row[position] == value]
                    actual = db.execute(f"SELECT * FROM {name} WHERE {where}", parameters)
                    assert Counter(actual.fetchall()) == Counter(expected)
                    actual = db.execute(
                        f"SELECT * FROM {name} WHERE {where} AND required = ?",
                        (*parameters, "a"),
                    )
                    assert Counter(actual.fetchall()) == Counter(
                        row for row in expected if row[2] == "a"
                    )

    @invariant()
    def matches_reference_model(self):
        self._assert_matches(self.db, self.current)
        if self.scopes:
            assert self.path.read_bytes() == self.committed_bytes
        else:
            assert self.current == self.committed

    def teardown(self):
        try:
            while self.scopes:
                if self.scopes[-1].context is not None:
                    self._exit_managed(rollback=True)
                else:
                    result = self.db.rollback_transaction()
                    self._finish(rollback=True)
                    self._transaction_result(result, "rollback")
            self.db.close()
            reopened = _open(self.path)
            try:
                self._assert_matches(reopened, self.committed)
            finally:
                reopened.close()
        finally:
            self.directory.cleanup()


def test_transaction_histories_match_reference_model(tmp_path):
    def machine():
        return TransactionMachine(tmp_path)

    set_hypothesis_home_dir(tmp_path / "hypothesis")
    try:
        run_state_machine_as_test(
            machine,
            settings=settings(
                max_examples=int(os.environ.get("COREDB_STATEFUL_EXAMPLES", "30")),
                stateful_step_count=int(os.environ.get("COREDB_STATEFUL_STEPS", "35")),
                deadline=None,
                database=None, print_blob=True,
            ),
        )
    finally:
        set_hypothesis_home_dir(None)
