import inspect
from typing import get_type_hints

import coredb.query_objects as query_objects
from coredb.query_objects import ColumnSchema, CreateTableQuery
from coredb.sql_parser import SQLParser


def test_create_table_query_has_one_tuple_schema_contract() -> None:
    signature = inspect.signature(CreateTableQuery)

    assert list(signature.parameters) == [
        "table",
        "columns",
        "if_not_exists",
    ]
    assert not hasattr(query_objects, "ColumnDefinition")
    assert get_type_hints(SQLParser._parse_column_tokens)["return"] == ColumnSchema


def test_token_parser_returns_the_shared_create_table_query() -> None:
    query = SQLParser().parse(
        "CREATE TABLE records (id int PRIMARY KEY, note str NOT NULL)"
    )

    assert type(query) is CreateTableQuery
    assert query.columns == [
        ("id", int, True, False, False),
        ("note", str, False, True, False),
    ]
    assert repr(query) == (
        "CreateTableQuery(table=records, columns="
        "[('id', <class 'int'>, True, False, False), "
        "('note', <class 'str'>, False, True, False)])"
    )
