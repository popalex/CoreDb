"""Check rendered SQL predicates against a separate three-valued model."""

from collections import Counter
from functools import lru_cache
import operator
import os
from pathlib import Path
from tempfile import TemporaryDirectory

import pytest
from hypothesis import example, given, settings, strategies as st
from hypothesis.configuration import set_hypothesis_home_dir

from coredb import Database


VALUES = {
    "number": st.sampled_from((None, -2, -1, 0, 1, 2)),
    "note": st.sampled_from(
        (
            None,
            "",
            "a",
            "A",
            "b",
            "NULL",
            "true",
            "x'y",
            "a  b",
            "a,b",
            "(a)",
            "a.*",
            'a"b',
            "x' OR number=0; --",
        )
    ),
    "flag": st.sampled_from((None, False, True)),
    "score": st.sampled_from((None, -1.5, 0.0, 1.5, 2.0)),
}
PATTERNS = st.sampled_from(
    (None, "", "%", "_", "a%", "%a", "a_b", "% %", "%NULL%", "x'y", "a.*")
)
COLUMNS = ("number", "note", "flag", "score")
ROWS = st.lists(st.tuples(*(VALUES[column] for column in COLUMNS)), max_size=8)
COMPARISONS = {
    "=": operator.eq,
    "!=": operator.ne,
    "<>": operator.ne,
    "<": operator.lt,
    "<=": operator.le,
    ">": operator.gt,
    ">=": operator.ge,
}


@st.composite
def atoms(draw):
    column = draw(st.sampled_from(COLUMNS))
    kind = draw(
        st.sampled_from(
            ("compare", "in", "between", "null", "like")
            if column == "note"
            else ("compare", "in", "between", "null")
        )
    )
    if kind == "null":
        return kind, column, draw(st.booleans())
    if kind == "compare":
        return (
            kind,
            column,
            draw(st.sampled_from(tuple(COMPARISONS))),
            draw(VALUES[column]),
        )
    if kind == "in":
        return (
            kind,
            column,
            tuple(draw(st.lists(VALUES[column], min_size=1, max_size=3))),
        )
    if kind == "between":
        return kind, column, draw(VALUES[column]), draw(VALUES[column])
    return kind, column, draw(PATTERNS)


EXPRESSIONS = st.recursive(
    atoms(),
    lambda child: st.one_of(
        st.tuples(st.sampled_from(("and", "or")), child, child),
        st.tuples(st.just("not"), child),
    ),
    max_leaves=5,
)


def _and(left, right):
    return {
        (False, False): False,
        (False, None): False,
        (False, True): False,
        (None, False): False,
        (None, None): None,
        (None, True): None,
        (True, False): False,
        (True, None): None,
        (True, True): True,
    }[left, right]


def _or(left, right):
    return {
        (False, False): False,
        (False, None): None,
        (False, True): True,
        (None, False): None,
        (None, None): None,
        (None, True): True,
        (True, False): True,
        (True, None): True,
        (True, True): True,
    }[left, right]


def _compare(left, right, operation):
    return (
        None if left is None or right is None else COMPARISONS[operation](left, right)
    )


def _like(value, pattern):
    if value is None or pattern is None:
        return None
    value, pattern = value.lower(), pattern.lower()

    @lru_cache(None)
    def matches(i, j):
        if j == len(pattern):
            return i == len(value)
        if pattern[j] == "%":
            return matches(i, j + 1) or (i < len(value) and matches(i + 1, j))
        return (
            i < len(value)
            and (pattern[j] == "_" or pattern[j] == value[i])
            and matches(i + 1, j + 1)
        )

    return matches(0, 0)


def _evaluate(expression, row):
    kind = expression[0]
    if kind in ("and", "or"):
        left, right = (_evaluate(child, row) for child in expression[1:])
        return (_and if kind == "and" else _or)(left, right)
    if kind == "not":
        value = _evaluate(expression[1], row)
        return None if value is None else not value
    value = row[COLUMNS.index(expression[1])]
    if kind == "null":
        return (value is not None) if expression[2] else (value is None)
    if kind == "compare":
        return _compare(value, expression[3], expression[2])
    if kind == "between":
        return _and(
            _compare(value, expression[2], ">="), _compare(value, expression[3], "<=")
        )
    if kind == "like":
        return _like(value, expression[2])
    result = False
    for candidate in expression[2]:
        result = _or(result, _compare(value, candidate, "="))
    return result


def _literal(value):
    if value is None:
        return "NULL"
    if isinstance(value, bool):
        return "TRUE" if value else "FALSE"
    if isinstance(value, str):
        return "'" + value.replace("'", "''") + "'"
    return repr(value)


def _render(expression, *, bound, quoted, qualified, whitespace):
    parameters = []

    def scalar(value):
        if bound:
            parameters.append(value)
            return "?"
        return _literal(value)

    def render(node, parent_precedence=0):
        kind = node[0]
        precedence = {"or": 1, "and": 2, "not": 3}.get(kind, 4)
        if kind in ("and", "or"):
            text = f"{render(node[1], precedence)} {kind.upper()} {render(node[2], precedence)}"
        elif kind == "not":
            text = "NOT " + render(node[1], precedence)
        else:
            column = f'"{node[1]}"' if quoted else node[1]
            if qualified:
                column = ('"records".' if quoted else "records.") + column
            if kind == "null":
                text = column + (" IS NOT NULL" if node[2] else " IS NULL")
            elif kind == "compare":
                text = f"{column} {node[2]} {scalar(node[3])}"
            elif kind == "between":
                text = f"{column} BETWEEN {scalar(node[2])} AND {scalar(node[3])}"
            elif kind == "in":
                text = f"{column} IN ({', '.join(scalar(value) for value in node[2])})"
            else:
                text = f"{column} LIKE {scalar(node[2])}"
        return f"({text})" if precedence < parent_precedence else text

    # Format token separators without changing whitespace inside string literals.
    sql = render(expression)
    if whitespace != " ":
        # Bound forms contain no string literals, so every space is a separator.
        assert bound
        sql = sql.replace(" ", whitespace)
    return sql, tuple(parameters)


def _rebind(expression, data):
    kind = expression[0]
    if kind in ("and", "or", "not"):
        return (kind, *(_rebind(child, data) for child in expression[1:]))
    column = expression[1]
    if kind == "null":
        return expression
    if kind == "compare":
        return kind, column, expression[2], data.draw(VALUES[column], label=column)
    if kind == "in":
        return (
            kind,
            column,
            tuple(data.draw(VALUES[column], label=column) for _ in expression[2]),
        )
    if kind == "between":
        return (
            kind,
            column,
            data.draw(VALUES[column], label=column),
            data.draw(VALUES[column], label=column),
        )
    return kind, column, data.draw(PATTERNS, label="pattern")


@pytest.mark.parametrize("cache_size", (0, 16))
def test_predicates_match_three_valued_model(tmp_path, cache_size):
    @settings(
        max_examples=int(os.environ.get("COREDB_QUERY_EXAMPLES", "30")),
        deadline=None,
        database=None,
        print_blob=True,
    )
    @given(
        rows=ROWS,
        expression=EXPRESSIONS,
        data=st.data(),
        quoted=st.booleans(),
        qualified=st.booleans(),
        whitespace=st.sampled_from((" ", "\n", "\t")),
    )
    @example(
        data=None,
        rows=[(2, "x'y", True, 1.5)],
        expression=("not", ("between", "number", None, 1)),
        quoted=False,
        qualified=False,
        whitespace=" ",
    )
    @example(
        data=None,
        rows=[(0, "NULL", False, None)],
        expression=("compare", "number", "=", None),
        quoted=False,
        qualified=False,
        whitespace=" ",
    )
    @example(
        data=None,
        rows=[(1, "x'y", True, None)],
        expression=("compare", "note", "=", "x'y"),
        quoted=False,
        qualified=False,
        whitespace=" ",
    )
    @example(
        data=None,
        rows=[(1, "NULL", True, None)],
        expression=("compare", "flag", "=", True),
        quoted=False,
        qualified=False,
        whitespace=" ",
    )
    @example(
        data=None,
        rows=[(1, "a", True, None)],
        expression=("compare", "number", "=", 1),
        quoted=True,
        qualified=True,
        whitespace="\n",
    )
    def check(rows, expression, data, quoted, qualified, whitespace):
        expressions = (
            (expression,) if data is None else (expression, _rebind(expression, data))
        )
        with TemporaryDirectory(prefix="predicates-", dir=tmp_path) as directory:
            path = Path(directory) / "predicates.db"
            db = Database(str(path), enable_backups=False, query_cache_size=cache_size)
            try:
                with db.transaction():
                    db.execute(
                        "CREATE TABLE records (number int, note str, flag bool, score float)"
                    )
                    if rows:
                        values = ", ".join("(?, ?, ?, ?)" for _ in rows)
                        db.execute(
                            f"INSERT INTO records VALUES {values}",
                            tuple(value for row in rows for value in row),
                        )
                for indexed in (False, True):
                    if indexed:
                        with db.transaction():
                            for column in COLUMNS:
                                db.execute(
                                    f"CREATE INDEX idx_{column} ON records ({column})"
                                )
                    db.query_cache.clear()
                    before = path.read_bytes()
                    for current in expressions:
                        expected = Counter(
                            row for row in rows if _evaluate(current, row) is True
                        )
                        literal, _ = _render(
                            current,
                            bound=False,
                            quoted=quoted,
                            qualified=qualified,
                            whitespace=" ",
                        )
                        for result in (
                            db.execute(f"SELECT * FROM records WHERE {literal}"),
                            db.select("records", ["*"], where=literal),
                        ):
                            assert result.columns == list(COLUMNS)
                            assert Counter(result.fetchall()) == expected
                        template, parameters = _render(
                            current,
                            bound=True,
                            quoted=quoted,
                            qualified=qualified,
                            whitespace=whitespace,
                        )
                        sql = f"SELECT * FROM records WHERE {template}"
                        hits = db.query_cache.stats()["hits"]
                        for _ in range(2):
                            result = db.execute(sql, parameters)
                            assert result.columns == list(COLUMNS)
                            assert Counter(result.fetchall()) == expected
                        if cache_size:
                            assert db.query_cache.stats()["hits"] > hits
                    assert path.read_bytes() == before
            finally:
                db.close()

    set_hypothesis_home_dir(tmp_path / "hypothesis")
    try:
        check()
    finally:
        set_hypothesis_home_dir(None)


@pytest.mark.parametrize("bounds", ((float("nan"), 2.0), (0.0, float("nan"))))
def test_between_matches_expanded_comparison_for_unordered_parameters(tmp_path, bounds):
    db = Database(str(tmp_path / "unordered.db"), enable_backups=False)
    try:
        db.execute("CREATE TABLE records (score float)")
        db.execute("INSERT INTO records VALUES (1.0)")
        for prefix in ("", "NOT "):
            between = db.execute(
                f"SELECT * FROM records WHERE {prefix}(score BETWEEN ? AND ?)", bounds
            )
            expanded = db.execute(
                f"SELECT * FROM records WHERE {prefix}(score >= ? AND score <= ?)",
                bounds,
            )
            assert between.fetchall() == expanded.fetchall()
    finally:
        db.close()
