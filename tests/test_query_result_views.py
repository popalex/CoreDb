import pytest

from coredb import Database, DuplicateResultColumnError
from coredb.result import QueryResult


def test_query_result_snapshots_constructor_inputs() -> None:
    columns = ["id", "note"]
    data = [[1, "original"]]
    result = QueryResult(columns, data)

    columns[0] = "changed"
    data[0][1] = "changed"
    data.append([2, "extra"])

    assert result.columns == ["id", "note"]
    assert result.to_list() == [(1, "original")]


def test_mapping_views_are_fresh_and_cannot_mutate_result() -> None:
    result = QueryResult(["id", "note"], [(1, "original")])

    first_rows = result.rows
    first_rows[0]["note"] = "mutated"
    first_rows.append({"id": 2, "note": "extra"})
    indexed = result[0]
    indexed["note"] = "also mutated"
    iterated = next(iter(result))
    iterated["note"] = "iterated mutation"

    assert result.rows == [{"id": 1, "note": "original"}]
    assert result.to_dicts() == [{"id": 1, "note": "original"}]
    assert result.to_list() == [(1, "original")]


@pytest.mark.parametrize(
    "mapping_view",
    [
        lambda result: result.rows,
        lambda result: result.to_dicts(),
        lambda result: list(result),
        lambda result: result[0],
        lambda result: result[:],
        lambda result: result.fetchone(),
        lambda result: result.fetchmany(1),
        lambda result: {"id": 1} in result,
    ],
)
def test_duplicate_columns_reject_lossy_dictionary_views(mapping_view) -> None:
    result = QueryResult(["id", "id"], [(1, 2)])

    with pytest.raises(DuplicateResultColumnError) as exc_info:
        mapping_view(result)

    assert exc_info.value.columns == ("id",)
    assert "fetchall()" in str(exc_info.value)


def test_duplicate_columns_remain_lossless_in_tuple_views() -> None:
    result = QueryResult(["id", "id"], [(1, 2), (3, 4)])

    assert result.columns == ["id", "id"]
    assert result.to_list() == [(1, 2), (3, 4)]
    assert result == [(1, 2), (3, 4)]
    assert (3, 4) in result
    assert result.fetchall() == [(1, 2), (3, 4)]


def test_duplicate_sql_projection_preserves_both_values(tmp_path) -> None:
    db = Database(str(tmp_path / "duplicate_projection.db"), enable_backups=False)
    db.execute("CREATE TABLE records (id int, note str)")
    db.execute("INSERT INTO records VALUES (1, 'one')")

    result = db.execute("SELECT id, id FROM records")

    assert result.columns == ["id", "id"]
    assert result.to_list() == [(1, 1)]
    with pytest.raises(DuplicateResultColumnError):
        result.rows
