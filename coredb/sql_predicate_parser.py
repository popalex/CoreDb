"""Token-stream parser for CoreDb WHERE predicate expressions."""

from __future__ import annotations

from typing import Any

from coredb.exceptions import InvalidSQLStatementError, WhereClauseError
from coredb.sql_ast import PlaceholderExpression
from coredb.sql_token_parser import SQLTokenCursor
from coredb.sql_tokenizer import SQLTokenKind, tokenize


class SQLPredicateParser:
    """Parse WHERE expressions into the evaluator's existing dictionary AST."""

    _SYMBOL_OPERATORS = frozenset({"=", "!=", "<>", "<", ">", "<=", ">="})

    def parse(
        self,
        expression: str,
        *,
        allow_placeholders: bool = False,
        placeholder_offset: int = 0,
    ) -> dict[str, Any]:
        try:
            self._cursor = SQLTokenCursor(tokenize(expression))
            self._allow_placeholders = allow_placeholders
            self._placeholder_index = placeholder_offset
            result = self._parse_or()
            self._cursor.finish_statement()
            return result
        except InvalidSQLStatementError as exc:
            raise WhereClauseError(exc.message) from exc

    def _parse_or(self) -> dict[str, Any]:
        expression = self._parse_and()
        while self._cursor.match(SQLTokenKind.KEYWORD, "OR") is not None:
            expression = {
                "op": "OR",
                "left": expression,
                "right": self._parse_and(),
            }
        return expression

    def _parse_and(self) -> dict[str, Any]:
        expression = self._parse_not()
        while self._cursor.match(SQLTokenKind.KEYWORD, "AND") is not None:
            expression = {
                "op": "AND",
                "left": expression,
                "right": self._parse_not(),
            }
        return expression

    def _parse_not(self) -> dict[str, Any]:
        if self._cursor.match(SQLTokenKind.KEYWORD, "NOT") is not None:
            return {"op": "NOT", "expr": self._parse_not()}
        return self._parse_primary()

    def _parse_primary(self) -> dict[str, Any]:
        if self._cursor.match(SQLTokenKind.LEFT_PAREN) is not None:
            expression = self._parse_or()
            self._cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")
            return expression
        return self._parse_comparison()

    def _parse_comparison(self) -> dict[str, Any]:
        column = self._parse_column()
        token = self._cursor.current

        if self._cursor.match(SQLTokenKind.KEYWORD, "IS") is not None:
            is_not = (
                self._cursor.match(SQLTokenKind.KEYWORD, "NOT") is not None
            )
            self._cursor.expect(
                SQLTokenKind.NULL,
                description="NULL",
            )
            return {
                "op": "IS NOT NULL" if is_not else "IS NULL",
                "left": column,
            }

        if (
            token.kind is SQLTokenKind.OPERATOR
            and token.value in self._SYMBOL_OPERATORS
        ):
            self._cursor.advance()
            operator = token.value
        elif token.kind is SQLTokenKind.KEYWORD and token.value in {
            "LIKE",
            "IN",
            "BETWEEN",
        }:
            self._cursor.advance()
            operator = token.value
        else:
            raise InvalidSQLStatementError(
                f"Expected comparison operator at position {token.position}"
            )

        if operator == "IN":
            self._cursor.expect(SQLTokenKind.LEFT_PAREN, description="'('")
            values = [self._parse_value()]
            while self._cursor.match(SQLTokenKind.COMMA) is not None:
                values.append(self._parse_value())
            self._cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")
            return {"op": operator, "left": column, "right": values}

        if operator == "BETWEEN":
            low = self._parse_value()
            self._cursor.expect_keyword("AND")
            high = self._parse_value()
            return {"op": operator, "left": column, "right": (low, high)}

        return {"op": operator, "left": column, "right": self._parse_value()}

    def _parse_column(self) -> str:
        token = self._cursor.expect(
            SQLTokenKind.IDENTIFIER,
            description="column name",
        )
        parts = [str(token.value)]
        while self._cursor.match(SQLTokenKind.DOT) is not None:
            part = self._cursor.expect(
                SQLTokenKind.IDENTIFIER,
                description="column name",
            )
            parts.append(str(part.value))
        return ".".join(parts)

    def _parse_value(self) -> Any:
        sign_token = self._cursor.match(SQLTokenKind.OPERATOR, "+")
        sign = 1
        if sign_token is None:
            sign_token = self._cursor.match(SQLTokenKind.OPERATOR, "-")
            if sign_token is not None:
                sign = -1

        token = self._cursor.current
        if sign_token is not None:
            if token.kind not in {SQLTokenKind.INTEGER, SQLTokenKind.FLOAT}:
                raise InvalidSQLStatementError(
                    f"Expected numeric literal at position {token.position}"
                )
            self._cursor.advance()
            return sign * token.value

        if token.kind in {
            SQLTokenKind.STRING,
            SQLTokenKind.INTEGER,
            SQLTokenKind.FLOAT,
            SQLTokenKind.BOOLEAN,
            SQLTokenKind.NULL,
        }:
            self._cursor.advance()
            return token.value

        # Preserve the legacy allowance for unquoted string values while the
        # public SQL subset transitions to a fully typed grammar.
        if token.kind is SQLTokenKind.IDENTIFIER:
            self._cursor.advance()
            return token.value

        if token.kind is SQLTokenKind.PLACEHOLDER:
            if self._allow_placeholders:
                self._cursor.advance()
                placeholder = PlaceholderExpression(
                    self._placeholder_index,
                    token.position,
                )
                self._placeholder_index += 1
                return placeholder
            raise InvalidSQLStatementError(
                "WHERE placeholders are not supported until structural binding"
            )

        raise InvalidSQLStatementError(
            f"Expected scalar value at position {token.position}"
        )
