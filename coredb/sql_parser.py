import logging
import re
from collections import OrderedDict
from typing import List, Optional, Tuple, Union

from coredb.cache_policy import query_contains_values
from coredb.exceptions import (InvalidSQLStatementError, UnsupportedSQLOperationError)
from coredb.query_objects import (BeginTransactionQuery, ColumnSchema,
                                  CommitTransactionQuery, CreateIndexQuery,
                                  CreateTableQuery, DeleteQuery,
                                  DropIndexQuery, DropTableQuery, ExplainQuery,
                                  InsertQuery,
                                  Query, RollbackTransactionQuery, SelectQuery,
                                  UpdateQuery)
from coredb.sql_ast import LiteralExpression, PlaceholderExpression
from coredb.sql_diagnostics import sql_fingerprint
from coredb.sql_predicate_parser import SQLPredicateParser
from coredb.sql_token_parser import SQLTokenCursor
from coredb.sql_tokenizer import SQLTokenKind, SQLTokenizer

logger = logging.getLogger(__name__)

class SQLParser:
    def __init__(self):
        """Initialize SQLParser with an LRU parse cache."""
        self._parse_cache: OrderedDict[str, Query] = OrderedDict()
        self._cache_max_size = 512
        self._cache_hits = 0
        self._cache_misses = 0
        self._tokenizer = SQLTokenizer()
    
    def parse(self, sql: str) -> Query:
        """
        Parse SQL string to Query object with LRU caching.
        
        Args:
            sql: SQL statement to parse
            
        Returns:
            Query object representing the parsed SQL
        """
        stripped = sql.strip()
        command_parts = stripped.split(None, 1)
        uses_token_parser = bool(
            command_parts
            and command_parts[0].lower() in {
                "delete",
                "create",
                "drop",
                "insert",
                "select",
                "update",
            }
        )

        # Token-parsed statements retain exact whitespace and terminators so
        # literal contents and malformed trailing input cannot alias a cached
        # statement. Legacy statements keep their existing cache behavior.
        normalized = (
            stripped
            if uses_token_parser
            else re.sub(r'\s+', ' ', stripped).rstrip(';')
        )
        
        # Check cache
        if normalized in self._parse_cache:
            self._cache_hits += 1
            self._parse_cache.move_to_end(normalized)
            logger.debug(
                "Parse cache HIT [fingerprint=%s]",
                sql_fingerprint(normalized),
            )
            return self._parse_cache[normalized]
        
        # Cache miss - parse and cache
        self._cache_misses += 1
        logger.debug(
            "Parse cache MISS [fingerprint=%s]",
            sql_fingerprint(normalized),
        )
        result = self._parse_uncached(normalized)
        if not query_contains_values(result):
            self._put_cache(normalized, result)
        return result
    
    def _put_cache(self, sql: str, query: Query) -> None:
        """Add query to cache with LRU eviction."""
        self._parse_cache[sql] = query
        if len(self._parse_cache) > self._cache_max_size:
            # Evict least recently used (first item)
            self._parse_cache.popitem(last=False)
    
    def cache_stats(self) -> dict:
        """Return cache statistics."""
        total = self._cache_hits + self._cache_misses
        hit_rate = self._cache_hits / total if total > 0 else 0.0
        return {
            'size': len(self._parse_cache),
            'max_size': self._cache_max_size,
            'hits': self._cache_hits,
            'misses': self._cache_misses,
            'hit_rate': hit_rate
        }
    
    def clear_cache(self) -> None:
        """Clear the parse cache."""
        self._parse_cache.clear()
        self._cache_hits = 0
        self._cache_misses = 0
    
    def _parse_uncached(self, sql: str) -> Query:
        """Parse SQL without caching (internal method)."""
        sql = sql.strip()
        command = sql.split()[0].lower()
        if command == "create":
            return self._parse_create(sql)
        elif command == "insert":
            return self._parse_insert(sql)
        elif command == "select":
            return self._parse_select(sql)
        elif command == "update":
            return self._parse_update(sql)
        elif command == "delete":
            return self._parse_delete(sql)
        elif command == "drop":
            return self._parse_drop(sql)
        elif command == "begin":
            return self._parse_begin(sql)
        elif command == "commit":
            return self._parse_commit(sql)
        elif command == "rollback":
            return self._parse_rollback(sql)
        elif command == "explain":
            return self._parse_explain(sql)
        else:
            raise UnsupportedSQLOperationError(command)

    # Add methods to parse transaction commands
    def _parse_begin(self, sql: str) -> BeginTransactionQuery:
        if sql.lower() != "begin transaction":
            raise InvalidSQLStatementError("Invalid BEGIN TRANSACTION statement")
        # return ("begin_transaction",)
        return BeginTransactionQuery()

    def _parse_commit(self, sql: str) -> CommitTransactionQuery:
        if sql.lower() != "commit":
            raise InvalidSQLStatementError("Invalid COMMIT statement")
        # return ("commit",)
        return CommitTransactionQuery()

    def _parse_rollback(self, sql: str) -> RollbackTransactionQuery:
        if sql.lower() != "rollback":
            raise InvalidSQLStatementError("Invalid ROLLBACK statement")
        # return ("rollback",)
        return RollbackTransactionQuery()
    
    def _parse_explain(self, sql: str) -> ExplainQuery:
        """Parse an EXPLAIN statement.
        
        Strips the EXPLAIN keyword and parses the remaining SQL.
        Returns an ExplainQuery wrapping the inner query.
        """
        # Strip 'EXPLAIN' prefix
        inner_sql = re.sub(r'^explain\s+', '', sql, flags=re.IGNORECASE).strip()
        if not inner_sql:
            raise InvalidSQLStatementError("EXPLAIN requires a SQL statement")
        
        # Parse the inner query
        inner_query = self._parse_uncached(inner_sql)
        return ExplainQuery(inner_query, inner_sql)

    def _parse_create(self, sql: str) -> Union[CreateTableQuery, CreateIndexQuery]:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("CREATE")
        if cursor.match(SQLTokenKind.KEYWORD, "TABLE") is not None:
            result = self._parse_create_table_tokens(cursor)
        elif cursor.match(SQLTokenKind.KEYWORD, "INDEX") is not None:
            result = self._parse_create_index_tokens(cursor)
        else:
            raise InvalidSQLStatementError(
                f"Expected TABLE or INDEX at position {cursor.current.position}"
            )
        cursor.finish_statement()
        return result

    def _parse_drop(self, sql: str) -> Union[DropTableQuery, DropIndexQuery]:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("DROP")
        if cursor.match(SQLTokenKind.KEYWORD, "TABLE") is not None:
            if_exists = False
            if cursor.match(SQLTokenKind.KEYWORD, "IF") is not None:
                cursor.expect_keyword("EXISTS")
                if_exists = True
            result: DropTableQuery | DropIndexQuery = DropTableQuery(
                self._parse_identifier(cursor, "table name"),
                if_exists=if_exists,
            )
        elif cursor.match(SQLTokenKind.KEYWORD, "INDEX") is not None:
            if_exists = False
            if cursor.match(SQLTokenKind.KEYWORD, "IF") is not None:
                cursor.expect_keyword("EXISTS")
                if_exists = True
            index = self._parse_identifier(cursor, "index name")
            cursor.expect_keyword("ON")
            table = self._parse_identifier(cursor, "table name")
            result = DropIndexQuery(table, index, if_exists=if_exists)
        else:
            raise UnsupportedSQLOperationError(
                f"DROP {cursor.current.value}"
            )
        cursor.finish_statement()
        return result

    def _parse_create_table_tokens(
        self,
        cursor: SQLTokenCursor,
    ) -> CreateTableQuery:
        if_not_exists = False
        if cursor.match(SQLTokenKind.KEYWORD, "IF") is not None:
            cursor.expect_keyword("NOT")
            cursor.expect_keyword("EXISTS")
            if_not_exists = True
        table = self._parse_identifier(cursor, "table name")
        cursor.expect(SQLTokenKind.LEFT_PAREN, description="'('")
        columns = [self._parse_column_tokens(cursor)]
        while cursor.match(SQLTokenKind.COMMA) is not None:
            columns.append(self._parse_column_tokens(cursor))
        cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")

        if sum(column[2] for column in columns) > 1:
            raise InvalidSQLStatementError("Multiple primary keys are not supported")
        return CreateTableQuery(
            table,
            columns,
            if_not_exists=if_not_exists,
        )

    def _parse_create_index_tokens(
        self,
        cursor: SQLTokenCursor,
    ) -> CreateIndexQuery:
        if_not_exists = False
        if cursor.match(SQLTokenKind.KEYWORD, "IF") is not None:
            cursor.expect_keyword("NOT")
            cursor.expect_keyword("EXISTS")
            if_not_exists = True
        index = self._parse_identifier(cursor, "index name")
        cursor.expect_keyword("ON")
        table = self._parse_identifier(cursor, "table name")
        cursor.expect(SQLTokenKind.LEFT_PAREN, description="'('")
        column = self._parse_identifier(cursor, "column name")
        cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")
        return CreateIndexQuery(
            table,
            index,
            column,
            if_not_exists=if_not_exists,
        )

    def _parse_column_tokens(
        self,
        cursor: SQLTokenCursor,
    ) -> ColumnSchema:
        name = self._parse_identifier(cursor, "column name")
        type_name = self._parse_identifier(cursor, "column type")
        column_type = self._get_type(type_name)
        primary_key = False
        not_null = False
        unique = False

        while cursor.current.kind in {SQLTokenKind.KEYWORD, SQLTokenKind.NULL}:
            if cursor.match(SQLTokenKind.KEYWORD, "PRIMARY") is not None:
                if primary_key:
                    raise InvalidSQLStatementError(
                        f"Duplicate PRIMARY KEY constraint on column '{name}'"
                    )
                cursor.expect_keyword("KEY")
                primary_key = True
            elif cursor.match(SQLTokenKind.KEYWORD, "NOT") is not None:
                if not_null:
                    raise InvalidSQLStatementError(
                        f"Duplicate NOT NULL constraint on column '{name}'"
                    )
                cursor.expect(SQLTokenKind.NULL, description="NULL")
                not_null = True
            elif cursor.match(SQLTokenKind.KEYWORD, "UNIQUE") is not None:
                if unique:
                    raise InvalidSQLStatementError(
                        f"Duplicate UNIQUE constraint on column '{name}'"
                    )
                unique = True
            elif cursor.match(SQLTokenKind.NULL) is not None:
                # CoreDb historically accepts an explicit NULL marker as the
                # nullable default.
                pass
            else:
                break

        return (name, column_type, primary_key, not_null, unique)

    def _get_type(self, type_str: str) -> type:
        type_map = {
            "int": int,
            "integer": int,
            "str": str,
            "text": str,
            "string": str,
            "float": float,
            "bool": bool,
            "boolean": bool
        }
        type_str = type_str.lower()
        if type_str not in type_map:
            raise InvalidSQLStatementError(f"Unsupported data type: {type_str}")
        return type_map[type_str]

    def _parse_insert(self, sql: str) -> InsertQuery:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("INSERT")
        cursor.expect_keyword("INTO")
        table = self._parse_identifier(cursor, "table name")

        columns = None
        if cursor.match(SQLTokenKind.LEFT_PAREN) is not None:
            columns = [self._parse_identifier(cursor, "column name")]
            while cursor.match(SQLTokenKind.COMMA) is not None:
                columns.append(self._parse_identifier(cursor, "column name"))
            cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")

        cursor.expect_keyword("VALUES")
        rows = []
        placeholder_index = 0
        while True:
            cursor.expect(SQLTokenKind.LEFT_PAREN, description="'('")
            row = []
            expression, placeholder_index = self._parse_scalar_expression(
                cursor, placeholder_index
            )
            row.append(expression)
            while cursor.match(SQLTokenKind.COMMA) is not None:
                expression, placeholder_index = self._parse_scalar_expression(
                    cursor, placeholder_index
                )
                row.append(expression)
            cursor.expect(SQLTokenKind.RIGHT_PAREN, description="')'")
            rows.append(tuple(row))
            if cursor.match(SQLTokenKind.COMMA) is None:
                break

        cursor.finish_statement()
        return InsertQuery(table, columns, rows)

    @staticmethod
    def _parse_identifier(
        cursor: SQLTokenCursor, description: str
    ) -> str:
        token = cursor.expect(SQLTokenKind.IDENTIFIER, description=description)
        if not isinstance(token.value, str):
            raise InvalidSQLStatementError(
                f"Expected {description} at position {token.position}"
            )
        return token.value

    @staticmethod
    def _parse_scalar_expression(
        cursor: SQLTokenCursor, placeholder_index: int
    ) -> tuple[LiteralExpression | PlaceholderExpression, int]:
        sign_token = cursor.match(SQLTokenKind.OPERATOR, "+")
        sign = 1
        if sign_token is None:
            sign_token = cursor.match(SQLTokenKind.OPERATOR, "-")
            if sign_token is not None:
                sign = -1

        token = cursor.current
        if sign_token is not None:
            if token.kind not in {SQLTokenKind.INTEGER, SQLTokenKind.FLOAT}:
                raise InvalidSQLStatementError(
                    f"Expected numeric literal at position {token.position}"
                )
            cursor.advance()
            if not isinstance(token.value, (int, float)) or isinstance(
                token.value, bool
            ):
                raise InvalidSQLStatementError(
                    f"Expected numeric literal at position {token.position}"
                )
            return (
                LiteralExpression(sign * token.value, sign_token.position),
                placeholder_index,
            )

        if token.kind in {
            SQLTokenKind.STRING,
            SQLTokenKind.INTEGER,
            SQLTokenKind.FLOAT,
            SQLTokenKind.BOOLEAN,
            SQLTokenKind.NULL,
        }:
            cursor.advance()
            return LiteralExpression(token.value, token.position), placeholder_index

        if token.kind is SQLTokenKind.PLACEHOLDER:
            cursor.advance()
            return (
                PlaceholderExpression(placeholder_index, token.position),
                placeholder_index + 1,
            )

        raise InvalidSQLStatementError(
            "Expected literal or parameter placeholder at position "
            f"{token.position}"
        )

    def _parse_select(self, sql: str) -> SelectQuery:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("SELECT")

        columns = [self._parse_column_reference(cursor, allow_star=True)]
        while cursor.match(SQLTokenKind.COMMA) is not None:
            columns.append(self._parse_column_reference(cursor, allow_star=True))

        cursor.expect_keyword("FROM")
        table = self._parse_identifier(cursor, "table name")

        join_type = None
        join_table = None
        join_condition = None
        if (
            cursor.current.kind is SQLTokenKind.KEYWORD
            and cursor.current.value in {"CROSS", "INNER", "LEFT", "RIGHT"}
        ):
            join_type = str(cursor.advance().value).lower()
            cursor.expect_keyword("JOIN")
        elif cursor.match(SQLTokenKind.KEYWORD, "JOIN") is not None:
            join_type = "inner"

        if join_type is not None:
            join_table = self._parse_identifier(cursor, "join table name")
            if join_type != "cross":
                cursor.expect_keyword("ON")
                condition_start = cursor.current.position
                self._parse_column_reference(cursor)
                cursor.expect(SQLTokenKind.OPERATOR, "=", "'='")
                self._parse_column_reference(cursor)
                join_condition = sql[
                    condition_start:cursor.current.position
                ].strip()

        where_clause = None
        where_ast = None
        if cursor.match(SQLTokenKind.KEYWORD, "WHERE") is not None:
            if cursor.current.kind in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                raise InvalidSQLStatementError("SELECT WHERE clause is empty")
            where_start = cursor.current.position
            depth = 0
            while cursor.current.kind not in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                token = cursor.current
                if token.kind is SQLTokenKind.LEFT_PAREN:
                    depth += 1
                elif token.kind is SQLTokenKind.RIGHT_PAREN:
                    depth -= 1
                elif (
                    depth == 0
                    and token.kind is SQLTokenKind.KEYWORD
                    and token.value in {"LIMIT", "OFFSET", "ORDER"}
                ):
                    break
                cursor.advance()
            where_clause = sql[where_start:cursor.current.position].strip()
            where_ast = SQLPredicateParser().parse(
                where_clause,
                allow_placeholders=True,
            )

        order_by = None
        order_direction = "ASC"
        if cursor.match(SQLTokenKind.KEYWORD, "ORDER") is not None:
            cursor.expect_keyword("BY")
            order_by = self._parse_column_reference(cursor)
            if cursor.current.kind is SQLTokenKind.KEYWORD and cursor.current.value in {
                "ASC",
                "DESC",
            }:
                order_direction = str(cursor.advance().value)

        limit = None
        if cursor.match(SQLTokenKind.KEYWORD, "LIMIT") is not None:
            limit_token = cursor.expect(SQLTokenKind.INTEGER, description="limit")
            limit = int(limit_token.value)

        offset = None
        if cursor.match(SQLTokenKind.KEYWORD, "OFFSET") is not None:
            offset_token = cursor.expect(SQLTokenKind.INTEGER, description="offset")
            offset = int(offset_token.value)

        cursor.finish_statement()
        return SelectQuery(
            table,
            columns,
            join_type,
            join_table,
            join_condition,
            where_clause,
            order_by,
            order_direction,
            limit,
            offset,
            where_ast,
        )

    @classmethod
    def _parse_column_reference(
        cls,
        cursor: SQLTokenCursor,
        *,
        allow_star: bool = False,
    ) -> str:
        if allow_star and cursor.match(SQLTokenKind.STAR) is not None:
            return "*"

        reference = cls._parse_identifier(cursor, "column name")
        if cursor.match(SQLTokenKind.DOT) is not None:
            if allow_star and cursor.match(SQLTokenKind.STAR) is not None:
                return f"{reference}.*"
            reference = (
                f"{reference}."
                f"{cls._parse_identifier(cursor, 'column name')}"
            )
        return reference

    def _parse_update(self, sql: str) -> UpdateQuery:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("UPDATE")
        table = self._parse_identifier(cursor, "table name")
        cursor.expect_keyword("SET")

        assignments = {}
        placeholder_index = 0
        while True:
            column = self._parse_identifier(cursor, "column name")
            if column in assignments:
                raise InvalidSQLStatementError(
                    f"Column '{column}' is assigned more than once"
                )
            cursor.expect(SQLTokenKind.OPERATOR, "=", "'='")
            expression, placeholder_index = self._parse_scalar_expression(
                cursor, placeholder_index
            )
            assignments[column] = expression
            if cursor.match(SQLTokenKind.COMMA) is None:
                break

        where_clause = None
        if cursor.match(SQLTokenKind.KEYWORD, "WHERE") is not None:
            if cursor.current.kind in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                raise InvalidSQLStatementError("UPDATE WHERE clause is empty")
            where_start = cursor.current.position
            while cursor.current.kind not in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                cursor.advance()
            where_clause = sql[where_start:cursor.current.position].strip()

        cursor.finish_statement()
        return UpdateQuery(table, assignments, where_clause)



    def _parse_delete(self, sql: str) -> DeleteQuery:
        cursor = SQLTokenCursor(self._tokenizer.tokenize(sql))
        cursor.expect_keyword("DELETE")
        cursor.expect_keyword("FROM")
        table = self._parse_identifier(cursor, "table name")

        where_clause = None
        where_ast = None
        if cursor.match(SQLTokenKind.KEYWORD, "WHERE") is not None:
            if cursor.current.kind in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                raise InvalidSQLStatementError("DELETE WHERE clause is empty")
            where_start = cursor.current.position
            while cursor.current.kind not in {
                SQLTokenKind.EOF,
                SQLTokenKind.SEMICOLON,
            }:
                cursor.advance()
            where_clause = sql[where_start:cursor.current.position].strip()
            where_ast = SQLPredicateParser().parse(
                where_clause,
                allow_placeholders=True,
            )

        cursor.finish_statement()
        return DeleteQuery(table, where_clause, where_ast)
