"""Compare every JOIN strategy with an independent pairwise row model."""

from collections import Counter
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import example, given, settings, strategies as st
from hypothesis.configuration import set_hypothesis_home_dir

from coredb import Database
from coredb.query_plan import JoinPlan


KEYS = st.sampled_from((None, -2, -1, 0, 1, 2))
TEXT = st.sampled_from((None, "", "a", "NULL", "x'y", "a OR b", "a,b"))
ROWS = st.lists(st.tuples(KEYS, TEXT), max_size=7)
STRATEGIES = (
    ("nested_loop", "right", None),
    ("hash_join", "left", None),
    ("hash_join", "right", None),
    ("sort_merge_join", "right", None),
    ("index_nested_loop", "right", "left"),
    ("index_nested_loop", "right", "right"),
)
STAR_COLUMNS = [
    "left_rows.k",
    "left_rows.value",
    "right_rows.k",
    "right_rows.value",
]
PROJECTED_COLUMNS = ["right_rows.value", "left_rows.k", "left_rows.value"]


def _reference_join(left, right, join_type):
    result = []
    matched_right = set()
    for left_key, left_value in left:
        matches = [
            index
            for index, (right_key, _) in enumerate(right)
            if left_key is not None and right_key is not None and left_key == right_key
        ]
        for index in matches:
            right_key, right_value = right[index]
            result.append((left_key, left_value, right_key, right_value))
        matched_right.update(matches)
        if join_type == "left" and not matches:
            result.append((left_key, left_value, None, None))
    if join_type == "right":
        result.extend(
            (None, None, key, value)
            for index, (key, value) in enumerate(right)
            if index not in matched_right
        )
    return result


def _seed(database, left, right):
    with database.transaction():
        for table, rows in (("left_rows", left), ("right_rows", right)):
            database.execute(f"CREATE TABLE {table} (k int, value str)")
            if rows:
                placeholders = ", ".join("(?, ?)" for _ in rows)
                database.execute(
                    f"INSERT INTO {table} VALUES {placeholders}",
                    tuple(value for row in rows for value in row),
                )
            database.execute(f"CREATE INDEX idx_{table} ON {table} (k)")


def _check_strategies(database, left, right, join_type, probe):
    expected = _reference_join(left, right, join_type)
    source = (
        f"FROM left_rows {join_type.upper()} JOIN right_rows "
        "ON left_rows.k = right_rows.k"
    )
    star_sql = f"SELECT * {source}"
    projected_sql = (
        f"SELECT {', '.join(PROJECTED_COLUMNS)} {source} "
        "WHERE right_rows.value IS NULL OR left_rows.value = ?"
    )
    for strategy, build_side, index_side in STRATEGIES:
        plan = JoinPlan(
            join_type=join_type,
            join_table="right_rows",
            strategy=strategy,
            join_column_left="k",
            join_column_right="k",
            build_side=build_side,
            index_side=index_side,
            index_name=f"idx_{index_side}_rows" if index_side else None,
        )
        with pytest.MonkeyPatch.context() as patch:
            patch.setattr(
                database.query_planner,
                "_choose_join_strategy",
                lambda **kwargs: plan,
            )
            database.query_cache.clear()
            explanation = database.explain(star_sql)["join"]
            assert explanation["strategy"] == strategy
            if strategy == "hash_join":
                assert explanation["build_side"] == build_side
            if index_side:
                assert explanation["index_side"] == index_side
                assert explanation["index_name"] == f"idx_{index_side}_rows"

            actual = database.execute(star_sql)
            assert actual.columns == STAR_COLUMNS
            assert Counter(actual.fetchall()) == Counter(expected)
            for value in (probe, "__absent__", probe):
                selected = [
                    (row[3], row[0], row[1])
                    for row in expected
                    if row[3] is None or (value is not None and row[1] == value)
                ]
                actual = database.execute(projected_sql, (value,))
                assert actual.columns == PROJECTED_COLUMNS
                assert Counter(actual.fetchall()) == Counter(selected)
            assert database.query_cache.stats()["hits"] >= 2


@pytest.mark.parametrize("join_type", ("inner", "left", "right"))
def test_join_strategies_match_reference_model(tmp_path, join_type):
    @settings(
        max_examples=int(os.environ.get("COREDB_QUERY_EXAMPLES", "30")),
        deadline=None,
        database=None,
        print_blob=True,
    )
    @given(left=ROWS, right=ROWS, probe=TEXT)
    @example(left=[], right=[], probe=None)
    @example(left=[], right=[(1, "x'y")], probe=None)
    @example(left=[(1, "NULL")], right=[], probe="NULL")
    @example(left=[(None, "a")], right=[(None, "a")], probe="a")
    @example(left=[(-2, None)], right=[(-2, "")], probe=None)
    @example(left=[(None, "")], right=[], probe=None)
    @example(left=[], right=[(None, "")], probe=None)
    @example(
        left=[(0, "x'y"), (0, "x'y")],
        right=[(0, "NULL"), (0, "NULL")],
        probe="x'y",
    )
    def check(left, right, probe):
        with TemporaryDirectory(prefix="join-", dir=tmp_path) as directory:
            database = Database(
                str(Path(directory) / "queries.db"),
                enable_backups=False,
                auto_recover=False,
            )
            try:
                _seed(database, left, right)
                _check_strategies(database, left, right, join_type, probe)
            finally:
                database.close()

    set_hypothesis_home_dir(tmp_path / "hypothesis")
    try:
        check()
    finally:
        set_hypothesis_home_dir(None)


@pytest.mark.parametrize("api", ("sql", "direct"))
def test_qualified_join_predicates_use_the_owning_column_type(tmp_path, api):
    database = Database(str(tmp_path / "qualified-types.db"), enable_backups=False)
    try:
        with database.transaction():
            database.execute("CREATE TABLE left_rows (k int, value int)")
            database.execute("CREATE TABLE right_rows (k int, value str)")
            database.execute("INSERT INTO left_rows VALUES (1, 7)")
            database.execute("INSERT INTO right_rows VALUES (1, '1')")
        columns = ["left_rows.value", "right_rows.value"]
        where = "left_rows.value = 7 AND right_rows.value = '1'"
        if api == "sql":
            actual = database.execute(
                f"SELECT {', '.join(columns)} FROM left_rows "
                "INNER JOIN right_rows ON left_rows.k = right_rows.k "
                f"WHERE {where}"
            )
        else:
            actual = database.select(
                "left_rows",
                columns,
                join_type="inner",
                join_table="right_rows",
                join_condition="left_rows.k = right_rows.k",
                where=where,
            )
        assert actual.columns == columns
        assert actual.fetchall() == [(7, "1")]
    finally:
        database.close()
