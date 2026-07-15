from dataclasses import FrozenInstanceError

import pytest

from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_tokenizer import SQLTokenKind, SQLTokenizer, tokenize


@pytest.fixture
def tokenizer() -> SQLTokenizer:
    return SQLTokenizer()


def test_tokenizes_supported_sql_categories(tokenizer: SQLTokenizer) -> None:
    sql = "SELECT users.name, ? FROM users WHERE age >= 18 AND active = TRUE;"

    tokens = tokenizer.tokenize(sql)

    assert [token.kind for token in tokens] == [
        SQLTokenKind.KEYWORD,
        SQLTokenKind.IDENTIFIER,
        SQLTokenKind.DOT,
        SQLTokenKind.IDENTIFIER,
        SQLTokenKind.COMMA,
        SQLTokenKind.PLACEHOLDER,
        SQLTokenKind.KEYWORD,
        SQLTokenKind.IDENTIFIER,
        SQLTokenKind.KEYWORD,
        SQLTokenKind.IDENTIFIER,
        SQLTokenKind.OPERATOR,
        SQLTokenKind.INTEGER,
        SQLTokenKind.KEYWORD,
        SQLTokenKind.IDENTIFIER,
        SQLTokenKind.OPERATOR,
        SQLTokenKind.BOOLEAN,
        SQLTokenKind.SEMICOLON,
        SQLTokenKind.EOF,
    ]
    assert [token.value for token in tokens] == [
        "SELECT",
        "users",
        ".",
        "name",
        ",",
        "?",
        "FROM",
        "users",
        "WHERE",
        "age",
        ">=",
        18,
        "AND",
        "active",
        "=",
        True,
        ";",
        None,
    ]


def test_preserves_and_decodes_string_literal_contents(
    tokenizer: SQLTokenizer,
) -> None:
    sql = "VALUES ('Doe, Jane', 'a = (b)', 'a   b', 'It''s fine', ';')"

    strings = [
        token
        for token in tokenizer.tokenize(sql)
        if token.kind is SQLTokenKind.STRING
    ]

    assert [token.value for token in strings] == [
        "Doe, Jane",
        "a = (b)",
        "a   b",
        "It's fine",
        ";",
    ]
    assert strings[3].lexeme == "'It''s fine'"


def test_tokenizes_quoted_identifiers_and_escaped_quotes(
    tokenizer: SQLTokenizer,
) -> None:
    tokens = tokenizer.tokenize('SELECT "order"."display""name" FROM "user data"')

    identifiers = [
        token.value
        for token in tokens
        if token.kind is SQLTokenKind.IDENTIFIER
    ]

    assert identifiers == ["order", 'display"name', "user data"]


@pytest.mark.parametrize(
    ("sql", "kind", "value"),
    [
        ("1", SQLTokenKind.INTEGER, 1),
        ("1.5", SQLTokenKind.FLOAT, 1.5),
        (".5", SQLTokenKind.FLOAT, 0.5),
        ("1e3", SQLTokenKind.FLOAT, 1000.0),
        ("NULL", SQLTokenKind.NULL, None),
        ("true", SQLTokenKind.BOOLEAN, True),
        ("FALSE", SQLTokenKind.BOOLEAN, False),
    ],
)
def test_decodes_typed_literals(
    tokenizer: SQLTokenizer,
    sql: str,
    kind: SQLTokenKind,
    value: object,
) -> None:
    token = tokenizer.tokenize(sql)[0]

    assert token.kind is kind
    assert token.value == value


def test_keeps_identifier_case_and_normalizes_keyword_value(
    tokenizer: SQLTokenizer,
) -> None:
    tokens = tokenizer.tokenize("sElEcT MixedCase FROM Users")

    assert [(token.kind, token.value, token.lexeme) for token in tokens[:-1]] == [
        (SQLTokenKind.KEYWORD, "SELECT", "sElEcT"),
        (SQLTokenKind.IDENTIFIER, "MixedCase", "MixedCase"),
        (SQLTokenKind.KEYWORD, "FROM", "FROM"),
        (SQLTokenKind.IDENTIFIER, "Users", "Users"),
    ]


def test_records_exact_source_spans(tokenizer: SQLTokenizer) -> None:
    sql = "  name = 'a  b'"

    name, operator, string, eof = tokenizer.tokenize(sql)

    assert (name.position, name.end, name.lexeme) == (2, 6, "name")
    assert (operator.position, operator.end, operator.lexeme) == (7, 8, "=")
    assert (string.position, string.end, string.lexeme) == (9, 15, "'a  b'")
    assert (eof.position, eof.end) == (len(sql), len(sql))


def test_returns_immutable_tokens_and_stream(tokenizer: SQLTokenizer) -> None:
    tokens = tokenizer.tokenize("SELECT * FROM users")

    assert isinstance(tokens, tuple)
    with pytest.raises(FrozenInstanceError):
        tokens[0].value = "UPDATE"  # type: ignore[misc]


def test_convenience_function_uses_same_tokenizer() -> None:
    assert tokenize("SELECT ?") == SQLTokenizer().tokenize("SELECT ?")


@pytest.mark.parametrize(
    ("sql", "message"),
    [
        ("SELECT 'unterminated", "Unterminated string literal at position 7"),
        ('SELECT "unterminated', "Unterminated quoted identifier at position 7"),
        ("SELECT @value", "Unexpected character at position 7"),
        ("SELECT ! value", "Unexpected character at position 7"),
        ("SELECT 1; SELECT 2", "Unexpected input after statement terminator"),
        ("SELECT 1;;", "Unexpected input after statement terminator"),
    ],
)
def test_rejects_malformed_input_with_project_exception(
    tokenizer: SQLTokenizer, sql: str, message: str
) -> None:
    with pytest.raises(InvalidSQLStatementError, match=message):
        tokenizer.tokenize(sql)


def test_allows_only_whitespace_after_statement_terminator(
    tokenizer: SQLTokenizer,
) -> None:
    tokens = tokenizer.tokenize("SELECT ';'; \n\t")

    assert tokens[-2].kind is SQLTokenKind.SEMICOLON
    assert tokens[-1].kind is SQLTokenKind.EOF


def test_empty_input_contains_only_eof(tokenizer: SQLTokenizer) -> None:
    tokens = tokenizer.tokenize("  \n")

    assert len(tokens) == 1
    assert tokens[0].kind is SQLTokenKind.EOF
    assert tokens[0].position == 3


def test_rejects_non_string_input(tokenizer: SQLTokenizer) -> None:
    with pytest.raises(TypeError, match="sql must be a string"):
        tokenizer.tokenize(None)  # type: ignore[arg-type]
