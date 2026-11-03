"""Regression coverage for executing planned ordinary SELECT index access."""

import pytest

from coredb.database import Database


@pytest.fixture
def indexed_db(tmp_path) -> Database:
    db = Database(str(tmp_path / "indexed-select.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, category str, enabled bool)")
    values = ", ".join(
        f"({position}, '{'even' if position % 2 == 0 else 'odd'}', "
        f"{'true' if position % 4 == 0 else 'false'})"
        for position in range(1, 13)
    )
    db.execute(f"INSERT INTO records VALUES {values}")
    db.execute("CREATE INDEX idx_records_category ON records (category)")
    return db


def _observe_filter_input(db: Database, monkeypatch) -> list[int]:
    observed_sizes = []
    original = db.query_executor._apply_where_filter_with_ast

    def observe(where, where_ast, rows, table, current_state):
        observed_sizes.append(len(rows))
        return original(where, where_ast, rows, table, current_state)

    monkeypatch.setattr(
        db.query_executor,
        "_apply_where_filter_with_ast",
        observe,
    )
    return observed_sizes


def test_planned_index_lookup_reduces_rows_before_predicate_evaluation(
    indexed_db,
    monkeypatch,
) -> None:
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)

    result = indexed_db.execute(
        "SELECT id FROM records WHERE category = 'even'"
    )

    assert result.fetchall() == [(2,), (4,), (6,), (8,), (10,), (12,)]
    assert observed_sizes == [6]


def test_index_candidates_still_receive_the_complete_and_predicate(
    indexed_db,
    monkeypatch,
) -> None:
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)

    result = indexed_db.execute(
        "SELECT id FROM records "
        "WHERE category = 'even' AND enabled = true"
    )

    assert result.fetchall() == [(4,), (8,), (12,)]
    assert observed_sizes == [6]


def test_cached_parameterized_plan_uses_each_execution_value(
    indexed_db,
    monkeypatch,
) -> None:
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)
    sql = "SELECT id FROM records WHERE category = ?"

    even = indexed_db.execute(sql, ("even",))
    odd = indexed_db.execute(sql, ("odd",))

    assert even.fetchall() == [(2,), (4,), (6,), (8,), (10,), (12,)]
    assert odd.fetchall() == [(1,), (3,), (5,), (7,), (9,), (11,)]
    assert observed_sizes == [6, 6]
    assert indexed_db.query_cache.stats()["hits"] >= 1


def test_index_lookup_preserves_no_match_semantics(
    indexed_db,
    monkeypatch,
) -> None:
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)

    result = indexed_db.execute(
        "SELECT id FROM records WHERE category = 'missing'"
    )

    assert result.fetchall() == []
    assert observed_sizes == [0]


def test_unusable_index_candidates_fall_back_to_a_full_scan(
    indexed_db,
    monkeypatch,
) -> None:
    indexed_db.storage._indexes["records"]["category"]["even"] = [999]
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)

    result = indexed_db.execute(
        "SELECT id FROM records WHERE category = 'even'"
    )

    assert result.fetchall() == [(2,), (4,), (6,), (8,), (10,), (12,)]
    assert observed_sizes == [12]


def test_transactional_index_overlay_is_used_before_commit(
    indexed_db,
    monkeypatch,
) -> None:
    indexed_db.begin_transaction()
    indexed_db.execute("INSERT INTO records VALUES (14, 'even', false)")
    observed_sizes = _observe_filter_input(indexed_db, monkeypatch)

    result = indexed_db.execute(
        "SELECT id FROM records WHERE category = 'even'"
    )

    assert result.fetchall() == [
        (2,), (4,), (6,), (8,), (10,), (12,), (14,),
    ]
    assert observed_sizes == [7]
    indexed_db.rollback_transaction()
