import pytest

from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_token_parser import SQLTokenCursor
from coredb.sql_tokenizer import SQLTokenKind, tokenize


def test_cursor_consumes_expected_tokens() -> None:
    cursor = SQLTokenCursor(tokenize("INSERT INTO users"))

    assert cursor.expect_keyword("insert").value == "INSERT"
    assert cursor.expect_keyword("INTO").value == "INTO"
    assert cursor.expect(SQLTokenKind.IDENTIFIER).value == "users"
    cursor.finish_statement()


def test_failed_match_does_not_advance_cursor() -> None:
    cursor = SQLTokenCursor(tokenize("VALUES (1)"))

    assert cursor.match(SQLTokenKind.IDENTIFIER) is None
    assert cursor.current.value == "VALUES"


def test_expect_reports_the_current_source_position() -> None:
    cursor = SQLTokenCursor(tokenize("INSERT users"))
    cursor.expect_keyword("INSERT")

    with pytest.raises(InvalidSQLStatementError, match="INTO at position 7"):
        cursor.expect_keyword("INTO")


def test_finish_statement_accepts_optional_terminator() -> None:
    cursor = SQLTokenCursor(tokenize("VALUES (1);"))
    cursor.expect_keyword("VALUES")
    cursor.expect(SQLTokenKind.LEFT_PAREN)
    cursor.expect(SQLTokenKind.INTEGER)
    cursor.expect(SQLTokenKind.RIGHT_PAREN)

    cursor.finish_statement()


def test_finish_statement_rejects_unconsumed_tokens() -> None:
    cursor = SQLTokenCursor(tokenize("VALUES (1)"))
    cursor.expect_keyword("VALUES")

    with pytest.raises(InvalidSQLStatementError, match="Unexpected token at position 7"):
        cursor.finish_statement()


def test_cursor_requires_an_eof_terminated_stream() -> None:
    tokens = tokenize("VALUES")

    with pytest.raises(ValueError, match="token stream must end with EOF"):
        SQLTokenCursor(tokens[:-1])
