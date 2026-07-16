import re

import pytest

from coredb import Database
from coredb.sql_parser import SQLParser
from coredb.where_clause import WhereClauseEvaluator


@pytest.fixture
def db(tmp_path) -> Database:
    database = Database(
        str(tmp_path / "value_free_caches.db"),
        enable_backups=False,
    )
    database.execute("CREATE TABLE records (id int, note str)")
    database.execute("INSERT INTO records VALUES (1, 'original')")
    return database


def _cache_state(db: Database) -> str:
    return repr(
        (
            db.parser._parse_cache,
            db.query_cache._cache,
            WhereClauseEvaluator._ast_cache,
        )
    )


@pytest.mark.parametrize(
    ("secret", "sql"),
    [
        (
            "synthetic-insert-cache-secret",
            "INSERT INTO records VALUES (2, 'synthetic-insert-cache-secret')",
        ),
        (
            "synthetic-update-cache-secret",
            "UPDATE records SET note='synthetic-update-cache-secret' WHERE id=1",
        ),
        (
            "synthetic-select-cache-secret",
            "SELECT id FROM records "
            "WHERE note='synthetic-select-cache-secret'",
        ),
        (
            "original",
            "DELETE FROM records WHERE note=original",
        ),
    ],
)
def test_literal_statements_do_not_retain_values(
    db: Database,
    secret: str,
    sql: str,
) -> None:
    WhereClauseEvaluator.clear_ast_cache()

    db.execute(sql)

    assert secret not in _cache_state(db)


def test_direct_where_clause_does_not_retain_value(db: Database) -> None:
    secret = "synthetic-direct-where-secret"
    db.execute("UPDATE records SET note=? WHERE id=1", (secret,))
    WhereClauseEvaluator.clear_ast_cache()

    assert db.select("records", ["id"], where=f"note='{secret}'") == [(1,)]

    assert secret not in repr(WhereClauseEvaluator._ast_cache)
    assert WhereClauseEvaluator.ast_cache_stats()["size"] == 0


def test_plan_cache_uses_opaque_exact_statement_keys(db: Database) -> None:
    secret = "synthetic-plan-key-secret"
    sql = f"INSERT INTO records VALUES (2, '{secret}')"

    db.execute(sql)

    keys = list(db.query_cache._cache)
    assert keys
    assert secret not in repr(keys)
    assert all(re.fullmatch(r"[0-9a-f]{64}", key[0]) for key in keys)
    assert db.query_cache._normalize_sql(sql) != sql


def test_parser_reparses_literal_statements_without_retention() -> None:
    parser = SQLParser()
    secret = "synthetic-parser-cache-secret"
    sql = f"SELECT * FROM records WHERE note='{secret}'"

    parser.parse(sql)
    misses_after_first = parser.cache_stats()["misses"]
    parser.parse(sql)

    stats = parser.cache_stats()
    assert stats["hits"] == 0
    assert stats["misses"] == misses_after_first + 1
    assert stats["size"] == 0
    assert secret not in repr(parser._parse_cache)


def test_parameterized_template_reuses_value_free_plan(db: Database) -> None:
    sql = "SELECT id FROM records WHERE note=?"
    first_secret = "synthetic-first-bound-secret"
    second_secret = "synthetic-second-bound-secret"
    db.execute("UPDATE records SET note=? WHERE id=1", (first_secret,))

    assert db.execute(sql, (first_secret,)) == [(1,)]
    stats_after_first = db.query_cache.stats()
    assert db.execute(sql, (second_secret,)) == []
    stats_after_second = db.query_cache.stats()

    assert stats_after_second["hits"] == stats_after_first["hits"] + 1
    assert first_secret not in _cache_state(db)
    assert second_secret not in _cache_state(db)
