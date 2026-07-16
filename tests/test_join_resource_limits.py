"""Regression coverage for bounded join intermediate materialization."""

from copy import deepcopy

import pytest

from coredb import QueryResourceLimitError as PublicQueryResourceLimitError
from coredb.database import Database
from coredb.exceptions import QueryResourceLimitError
from coredb.sql_parser import SQLParser


JOIN_SQL = (
    "SELECT parents.id, children.parent_id FROM parents "
    "INNER JOIN children ON parents.id = children.parent_id"
)


def _create_join_tables(db: Database, *, indexed: bool = False) -> None:
    db.execute("CREATE TABLE parents (id int)")
    db.execute("CREATE TABLE children (id int, parent_id int)")
    if indexed:
        db.execute("CREATE INDEX idx_children_parent ON children (parent_id)")
    db.execute("INSERT INTO parents VALUES (1), (2)")
    db.execute("INSERT INTO children VALUES (10, 1), (20, 2)")


def _planned_strategy(db: Database) -> str:
    query = SQLParser().parse(JOIN_SQL)
    state = db.transactions.get_current_state()
    return db.query_planner.plan(query, state).join_plan.strategy


def test_query_resource_limit_error_is_public() -> None:
    assert PublicQueryResourceLimitError is QueryResourceLimitError


@pytest.mark.parametrize("invalid_limit", [0, -1, True, 1.5, "10"])
def test_join_limit_requires_a_positive_integer(tmp_path, invalid_limit) -> None:
    with pytest.raises(ValueError, match="max_join_rows must be a positive integer"):
        Database(str(tmp_path / "invalid.db"), max_join_rows=invalid_limit)


def test_cross_join_allows_the_exact_configured_boundary(tmp_path) -> None:
    db = Database(str(tmp_path / "exact.db"), max_join_rows=4)
    _create_join_tables(db)

    result = db.execute(
        "SELECT parents.id, children.id FROM parents CROSS JOIN children"
    )

    assert result.row_count == 4


def test_cross_join_rejects_oversized_product_before_limit_and_preserves_state(
    tmp_path,
) -> None:
    db = Database(str(tmp_path / "cross.db"), max_join_rows=3)
    _create_join_tables(db)
    state = deepcopy(db.transactions.get_current_state())
    revision = db.storage.revision

    with pytest.raises(QueryResourceLimitError) as exc_info:
        db.execute(
            "SELECT parents.id, children.id FROM parents CROSS JOIN children LIMIT 1"
        )

    assert exc_info.value.resource == "intermediate row count"
    assert exc_info.value.limit == 3
    assert exc_info.value.actual == 4
    assert "would materialize at least 4 rows" in str(exc_info.value)
    assert db.transactions.get_current_state() == state
    assert db.storage.revision == revision
    assert db.execute("SELECT id FROM parents").row_count == 2


@pytest.mark.parametrize(
    ("strategy", "indexed", "hash_threshold", "sort_threshold"),
    [
        ("nested_loop", False, 100, 500),
        ("hash_join", False, 1, 500),
        ("sort_merge_join", False, 1, 1),
        ("index_nested_loop", True, 1, 1),
    ],
)
def test_each_join_strategy_enforces_the_shared_materialization_limit(
    tmp_path,
    strategy,
    indexed,
    hash_threshold,
    sort_threshold,
) -> None:
    db = Database(str(tmp_path / f"{strategy}.db"), max_join_rows=1)
    _create_join_tables(db, indexed=indexed)
    db.query_planner.HASH_JOIN_THRESHOLD = hash_threshold
    db.query_planner.SORT_MERGE_THRESHOLD = sort_threshold

    assert _planned_strategy(db) == strategy
    with pytest.raises(QueryResourceLimitError) as exc_info:
        db.execute(JOIN_SQL)

    assert exc_info.value.limit == 1
    assert exc_info.value.actual == 2
