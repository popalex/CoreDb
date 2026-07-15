"""Reusable cursor utilities for token-stream SQL parsers."""

from __future__ import annotations

from collections.abc import Sequence

from coredb.exceptions import InvalidSQLStatementError
from coredb.sql_tokenizer import SQLToken, SQLTokenKind, SQLTokenValue


class SQLTokenCursor:
    """Consume a tokenizer result with consistent position-aware errors."""

    def __init__(self, tokens: Sequence[SQLToken]):
        self._tokens = tuple(tokens)
        self._position = 0
        if not self._tokens or self._tokens[-1].kind is not SQLTokenKind.EOF:
            raise ValueError("token stream must end with EOF")

    @property
    def current(self) -> SQLToken:
        return self._tokens[self._position]

    def advance(self) -> SQLToken:
        token = self.current
        if token.kind is not SQLTokenKind.EOF:
            self._position += 1
        return token

    def match(
        self,
        kind: SQLTokenKind,
        value: SQLTokenValue | None = None,
    ) -> SQLToken | None:
        token = self.current
        if token.kind is not kind:
            return None
        if value is not None and token.value != value:
            return None
        self.advance()
        return token

    def expect(
        self,
        kind: SQLTokenKind,
        value: SQLTokenValue | None = None,
        description: str | None = None,
    ) -> SQLToken:
        token = self.match(kind, value)
        if token is not None:
            return token

        expected = description or kind.value.replace("_", " ")
        raise InvalidSQLStatementError(
            f"Expected {expected} at position {self.current.position}"
        )

    def expect_keyword(self, keyword: str) -> SQLToken:
        return self.expect(
            SQLTokenKind.KEYWORD,
            keyword.upper(),
            keyword.upper(),
        )

    def finish_statement(self) -> None:
        self.match(SQLTokenKind.SEMICOLON)
        if self.current.kind is not SQLTokenKind.EOF:
            raise InvalidSQLStatementError(
                f"Unexpected token at position {self.current.position}"
            )
