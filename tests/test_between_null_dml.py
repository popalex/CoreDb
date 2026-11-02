"""Keep NULL-bound BETWEEN filters consistent for persisted mutations."""

import pytest

from coredb import Database


@pytest.mark.parametrize(
    "operation", ("sql_update", "direct_update", "sql_delete", "direct_delete")
)
@pytest.mark.parametrize(
    ("predicate", "selected"),
    (("NOT (number BETWEEN NULL AND 1)", 2), ("NOT (number BETWEEN 1 AND NULL)", 0)),
)
def test_between_null_bound_mutations_preserve_other_rows(
    tmp_path, operation, predicate, selected
):
    path = str(tmp_path / "between.db")
    db = Database(path, enable_backups=False)
    try:
        with db.transaction():
            db.execute("CREATE TABLE records (number int, status str)")
            db.execute("INSERT INTO records VALUES (0, 'original'), (2, 'original')")
        if operation == "sql_update":
            result = db.execute(
                f"UPDATE records SET status='changed' WHERE {predicate}"
            )
        elif operation == "direct_update":
            result = db.update("records", {"status": "changed"}, where_clause=predicate)
        elif operation == "sql_delete":
            result = db.execute(f"DELETE FROM records WHERE {predicate}")
        else:
            result = db.delete("records", where_clause=predicate)
        assert result.rows_affected == 1
    finally:
        db.close()
    reopened = Database(path, enable_backups=False)
    try:
        if operation.endswith("update"):
            expected = [
                (number, "changed" if number == selected else "original")
                for number in (0, 2)
            ]
        else:
            expected = [(number, "original") for number in (0, 2) if number != selected]
        assert (
            reopened.execute("SELECT * FROM records ORDER BY number").fetchall()
            == expected
        )
    finally:
        reopened.close()
