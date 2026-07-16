"""Lexical analysis for CoreDb's supported SQL subset.

The tokenizer is intentionally independent from the legacy regex parser.  It
provides the lossless, quote-aware token stream that the typed AST parser and
parameter binder can adopt incrementally.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from enum import Enum

from coredb.exceptions import InvalidSQLStatementError


class SQLTokenKind(str, Enum):
    """Kinds of token recognized by :class:`SQLTokenizer`."""

    KEYWORD = "keyword"
    IDENTIFIER = "identifier"
    STRING = "string"
    INTEGER = "integer"
    FLOAT = "float"
    BOOLEAN = "boolean"
    NULL = "null"
    PLACEHOLDER = "placeholder"
    OPERATOR = "operator"
    COMMA = "comma"
    DOT = "dot"
    LEFT_PAREN = "left_paren"
    RIGHT_PAREN = "right_paren"
    STAR = "star"
    SEMICOLON = "semicolon"
    EOF = "eof"


SQLTokenValue = str | int | float | bool | None


@dataclass(frozen=True, slots=True)
class SQLToken:
    """An immutable token with its decoded value and source span."""

    kind: SQLTokenKind
    value: SQLTokenValue
    lexeme: str
    position: int
    end: int


class SQLTokenizer:
    """Tokenize one CoreDb SQL statement without altering literal contents."""

    _KEYWORDS = frozenset(
        {
            "AND",
            "AS",
            "ASC",
            "BEGIN",
            "BETWEEN",
            "BY",
            "COMMIT",
            "CREATE",
            "CROSS",
            "DELETE",
            "DESC",
            "DROP",
            "EXPLAIN",
            "EXISTS",
            "FROM",
            "IF",
            "IN",
            "INDEX",
            "INNER",
            "INSERT",
            "INTO",
            "IS",
            "JOIN",
            "KEY",
            "LEFT",
            "LIKE",
            "LIMIT",
            "NOT",
            "OFFSET",
            "ON",
            "OR",
            "ORDER",
            "OUTER",
            "PRIMARY",
            "RIGHT",
            "ROLLBACK",
            "SELECT",
            "SET",
            "TABLE",
            "TRANSACTION",
            "UNIQUE",
            "UPDATE",
            "VALUES",
            "WHERE",
        }
    )
    _NUMBER = re.compile(
        r"(?:\d+\.\d*|\.\d+|\d+)(?:[eE][+-]?\d+)?"
    )
    _TWO_CHARACTER_OPERATORS = frozenset({"<=", ">=", "!=", "<>"})
    _ONE_CHARACTER_OPERATORS = frozenset({"=", "<", ">", "+", "-", "/", "%"})
    _PUNCTUATION = {
        ",": SQLTokenKind.COMMA,
        ".": SQLTokenKind.DOT,
        "(": SQLTokenKind.LEFT_PAREN,
        ")": SQLTokenKind.RIGHT_PAREN,
        "*": SQLTokenKind.STAR,
    }

    def tokenize(self, sql: str) -> tuple[SQLToken, ...]:
        """Return an immutable token stream terminated by an EOF token.

        CoreDb accepts one statement per execution call.  A semicolon is
        therefore allowed only as the final non-whitespace character.
        """

        if not isinstance(sql, str):
            raise TypeError("sql must be a string")

        tokens: list[SQLToken] = []
        position = 0

        while position < len(sql):
            character = sql[position]

            if character.isspace():
                position += 1
                continue

            if character == "'":
                value, end = self._read_quoted(sql, position, "'", "string literal")
                tokens.append(
                    SQLToken(
                        SQLTokenKind.STRING,
                        value,
                        sql[position:end],
                        position,
                        end,
                    )
                )
                position = end
                continue

            if character == '"':
                value, end = self._read_quoted(
                    sql, position, '"', "quoted identifier"
                )
                tokens.append(
                    SQLToken(
                        SQLTokenKind.IDENTIFIER,
                        value,
                        sql[position:end],
                        position,
                        end,
                    )
                )
                position = end
                continue

            if character == "?":
                tokens.append(
                    SQLToken(
                        SQLTokenKind.PLACEHOLDER,
                        "?",
                        character,
                        position,
                        position + 1,
                    )
                )
                position += 1
                continue

            if character == ";":
                tokens.append(
                    SQLToken(
                        SQLTokenKind.SEMICOLON,
                        ";",
                        character,
                        position,
                        position + 1,
                    )
                )
                trailing_position = position + 1
                while trailing_position < len(sql) and sql[trailing_position].isspace():
                    trailing_position += 1
                if trailing_position != len(sql):
                    raise InvalidSQLStatementError(
                        "Unexpected input after statement terminator at position "
                        f"{trailing_position}"
                    )
                position = trailing_position
                break

            number_match = self._NUMBER.match(sql, position)
            if number_match is not None:
                lexeme = number_match.group(0)
                end = number_match.end()
                if any(marker in lexeme for marker in (".", "e", "E")):
                    kind = SQLTokenKind.FLOAT
                    value: SQLTokenValue = float(lexeme)
                else:
                    kind = SQLTokenKind.INTEGER
                    value = int(lexeme)
                tokens.append(SQLToken(kind, value, lexeme, position, end))
                position = end
                continue

            if self._is_identifier_start(character):
                end = position + 1
                while end < len(sql) and self._is_identifier_part(sql[end]):
                    end += 1
                lexeme = sql[position:end]
                normalized = lexeme.upper()
                if normalized == "NULL":
                    kind = SQLTokenKind.NULL
                    value = None
                elif normalized in {"TRUE", "FALSE"}:
                    kind = SQLTokenKind.BOOLEAN
                    value = normalized == "TRUE"
                elif normalized in self._KEYWORDS:
                    kind = SQLTokenKind.KEYWORD
                    value = normalized
                else:
                    kind = SQLTokenKind.IDENTIFIER
                    value = lexeme
                tokens.append(SQLToken(kind, value, lexeme, position, end))
                position = end
                continue

            two_characters = sql[position : position + 2]
            if two_characters in self._TWO_CHARACTER_OPERATORS:
                tokens.append(
                    SQLToken(
                        SQLTokenKind.OPERATOR,
                        two_characters,
                        two_characters,
                        position,
                        position + 2,
                    )
                )
                position += 2
                continue

            if character in self._ONE_CHARACTER_OPERATORS:
                tokens.append(
                    SQLToken(
                        SQLTokenKind.OPERATOR,
                        character,
                        character,
                        position,
                        position + 1,
                    )
                )
                position += 1
                continue

            punctuation_kind = self._PUNCTUATION.get(character)
            if punctuation_kind is not None:
                tokens.append(
                    SQLToken(
                        punctuation_kind,
                        character,
                        character,
                        position,
                        position + 1,
                    )
                )
                position += 1
                continue

            raise InvalidSQLStatementError(
                f"Unexpected character at position {position}"
            )

        tokens.append(
            SQLToken(SQLTokenKind.EOF, None, "", len(sql), len(sql))
        )
        return tuple(tokens)

    @staticmethod
    def _is_identifier_start(character: str) -> bool:
        return character == "_" or character.isalpha()

    @staticmethod
    def _is_identifier_part(character: str) -> bool:
        return character == "_" or character.isalnum()

    @staticmethod
    def _read_quoted(
        sql: str, position: int, quote: str, description: str
    ) -> tuple[str, int]:
        """Decode a SQL-quoted value, including doubled quote escaping."""

        value: list[str] = []
        current = position + 1
        while current < len(sql):
            character = sql[current]
            if character != quote:
                value.append(character)
                current += 1
                continue
            if current + 1 < len(sql) and sql[current + 1] == quote:
                value.append(quote)
                current += 2
                continue
            return "".join(value), current + 1

        raise InvalidSQLStatementError(
            f"Unterminated {description} at position {position}"
        )


def tokenize(sql: str) -> tuple[SQLToken, ...]:
    """Tokenize a SQL statement using a fresh :class:`SQLTokenizer`."""

    return SQLTokenizer().tokenize(sql)
