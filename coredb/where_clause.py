"""
WHERE Clause Evaluator for CoreDb.

This module provides robust WHERE clause parsing and evaluation with support for:
- Comparison operators: =, <, >, <=, >=, !=, LIKE, IN, BETWEEN,
  IS NULL, IS NOT NULL
- Logical operators: AND, OR, NOT
- Type-aware comparisons using the centralized type system
- AST caching for performance optimization
"""

import re
from collections import OrderedDict
from typing import Any, Dict, List, Optional, Callable, ClassVar
import logging

from coredb.exceptions import WhereClauseError
from coredb.sql_diagnostics import sql_fingerprint
from coredb.sql_ast import BoundParameterExpression
from coredb.sql_predicate_parser import SQLPredicateParser

logger = logging.getLogger(__name__)


class WhereClauseEvaluator:
    """
    Evaluates WHERE clauses with support for multiple operators and logical combinations.
    
    Examples:
        - Simple: "id = 5"
        - Comparison: "age > 18"
        - String matching: "name LIKE 'John%'"
        - Multiple conditions: "age > 18 AND status = 'active'"
        - Complex: "(age > 18 OR status = 'admin') AND deleted = 0"
    """
    
    # Class-level AST cache shared across all instances
    _ast_cache: ClassVar[OrderedDict] = OrderedDict()
    _ast_cache_max_size: ClassVar[int] = 256
    _ast_cache_hits: ClassVar[int] = 0
    _ast_cache_misses: ClassVar[int] = 0
    
    def __init__(self, table: str, get_column_metadata_fn: Callable, cast_value_fn: Callable):
        """
        Initialize the WHERE clause evaluator.
        
        Args:
            table: Table name for column metadata lookup
            get_column_metadata_fn: Function to get column metadata (name, type, constraints)
            cast_value_fn: Function to cast values to proper types
        """
        self.table = table
        self._get_column_metadata = get_column_metadata_fn
        self._cast_value = cast_value_fn
        
        # Operator precedence: NOT > AND > OR
        self._logical_operators = ['OR', 'AND', 'NOT']
        
        # Comparison operators (order matters - check longer ones first)
        self._comparison_operators = ['<=', '>=', '!=', '<>', '<', '>', '=', 'LIKE', 'IN', 'BETWEEN']
    
    @classmethod
    def ast_cache_stats(cls) -> dict:
        """Return AST cache statistics."""
        total = cls._ast_cache_hits + cls._ast_cache_misses
        hit_rate = cls._ast_cache_hits / total if total > 0 else 0.0
        return {
            'size': len(cls._ast_cache),
            'max_size': cls._ast_cache_max_size,
            'hits': cls._ast_cache_hits,
            'misses': cls._ast_cache_misses,
            'hit_rate': hit_rate
        }
    
    @classmethod
    def clear_ast_cache(cls) -> None:
        """Clear the AST cache."""
        cls._ast_cache.clear()
        cls._ast_cache_hits = 0
        cls._ast_cache_misses = 0
    
    def evaluate(self, where_clause: str, rows: List[Dict], 
                 pre_parsed_ast: Optional[Dict] = None,
                 compiled_patterns: Optional[Dict[str, Any]] = None) -> List[Dict]:
        """
        Evaluate a WHERE clause against a list of rows.
        
        Args:
            where_clause: WHERE clause string (e.g., "age > 18 AND status = 'active'")
            rows: List of row dictionaries to filter
            pre_parsed_ast: Optional pre-parsed expression tree (from query plan)
            compiled_patterns: Optional pre-compiled LIKE patterns (from query plan)
            
        Returns:
            Filtered list of rows matching the WHERE condition
        """
        if not where_clause or not rows:
            return rows
        
        # Use pre-parsed AST if provided (from query plan)
        if pre_parsed_ast is not None:
            expr_tree = pre_parsed_ast
        else:
            # Get or parse the expression tree (with caching)
            expr_tree = self._get_or_parse_ast(where_clause)
        
        # Evaluate the expression tree against each row
        try:
            return [
                row
                for row in rows
                if self._eval_expression(expr_tree, row, compiled_patterns)
                is True
            ]
        except Exception as exc:
            logger.error(
                "Error evaluating WHERE clause [fingerprint=%s error_type=%s]",
                sql_fingerprint(where_clause),
                type(exc).__name__,
            )
            raise WhereClauseError("Invalid WHERE clause") from exc
    
    def _get_or_parse_ast(self, where_clause: str) -> Dict:
        """Get cached AST or parse and cache it."""
        if where_clause in self._ast_cache:
            self.__class__._ast_cache_hits += 1
            self._ast_cache.move_to_end(where_clause)
            logger.debug(
                "WHERE AST cache HIT [fingerprint=%s]",
                sql_fingerprint(where_clause),
            )
            return self._ast_cache[where_clause]
        
        # Cache miss - parse and cache
        self.__class__._ast_cache_misses += 1
        logger.debug(
            "WHERE AST cache MISS [fingerprint=%s]",
            sql_fingerprint(where_clause),
        )
        ast = self._parse_expression(where_clause)
        
        # Add to cache with LRU eviction
        self._ast_cache[where_clause] = ast
        if len(self._ast_cache) > self._ast_cache_max_size:
            self._ast_cache.popitem(last=False)
        
        return ast
    
    def _parse_expression(self, expr: str) -> Dict:
        """
        Parse a WHERE expression into a tree structure.
        
        Returns a dict representing the expression tree:
        - Comparison: {'op': '=', 'left': 'column', 'right': 'value'}
        - Logical: {'op': 'AND', 'left': {...}, 'right': {...}}
        - Unary: {'op': 'NOT', 'expr': {...}}
        """
        return SQLPredicateParser().parse(expr)

        expr = expr.strip()
        
        # Handle parentheses - find outermost level
        if expr.startswith('(') and expr.endswith(')'):
            # Check if these are the outermost matching parens
            depth = 0
            for i, char in enumerate(expr):
                if char == '(':
                    depth += 1
                elif char == ')':
                    depth -= 1
                    if depth == 0 and i < len(expr) - 1:
                        # Not outermost parens, break
                        break
            else:
                # Outermost parens, strip them
                return self._parse_expression(expr[1:-1])
        
        # Check if this is a BETWEEN expression before splitting on AND
        # BETWEEN takes precedence over logical AND
        if re.search(r'\bBETWEEN\b', expr, re.IGNORECASE):
            # This is likely a BETWEEN expression, parse it as a comparison
            return self._parse_comparison(expr)
        
        # Try to split on OR (lowest precedence)
        or_split = self._split_on_logical_operator(expr, 'OR')
        if or_split:
            left, right = or_split
            return {
                'op': 'OR',
                'left': self._parse_expression(left),
                'right': self._parse_expression(right)
            }
        
        # Try to split on AND
        and_split = self._split_on_logical_operator(expr, 'AND')
        if and_split:
            left, right = and_split
            return {
                'op': 'AND',
                'left': self._parse_expression(left),
                'right': self._parse_expression(right)
            }
        
        # Handle NOT (highest precedence for logical operators)
        if expr.upper().startswith('NOT '):
            return {
                'op': 'NOT',
                'expr': self._parse_expression(expr[4:])
            }
        
        # Must be a comparison expression
        return self._parse_comparison(expr)
    
    def _split_on_logical_operator(self, expr: str, operator: str) -> Optional[tuple]:
        """
        Split expression on a logical operator, respecting parentheses.
        
        Returns (left, right) if operator found at top level, None otherwise.
        """
        depth = 0
        in_quotes = False
        quote_char = None
        i = 0
        
        while i < len(expr):
            char = expr[i]
            
            # Handle quotes
            if char in ('"', "'"):
                if not in_quotes:
                    in_quotes = True
                    quote_char = char
                elif char == quote_char:
                    in_quotes = False
                    quote_char = None
            
            # Only process outside quotes
            if not in_quotes:
                if char == '(':
                    depth += 1
                elif char == ')':
                    depth -= 1
                elif depth == 0:
                    # Check for operator at top level
                    remaining = expr[i:]
                    pattern = r'^\s+' + operator + r'\s+'
                    match = re.match(pattern, remaining, re.IGNORECASE)
                    if match:
                        left = expr[:i]
                        right = expr[i + len(match.group()):]
                        return (left.strip(), right.strip())
            
            i += 1
        
        return None
    
    def _parse_comparison(self, expr: str) -> Dict:
        """
        Parse a comparison expression like "age > 18" or "name LIKE 'John%'".
        
        Returns: {'op': operator, 'left': column, 'right': value}
        For BETWEEN: {'op': 'BETWEEN', 'left': column, 'right': (low, high)}
        For IN: {'op': 'IN', 'left': column, 'right': [values]}
        """
        expr = expr.strip()
        
        # Special handling for BETWEEN: "age BETWEEN 18 AND 65"
        between_match = re.match(r'(.+?)\s+BETWEEN\s+(.+?)\s+AND\s+(.+)', expr, re.IGNORECASE)
        if between_match:
            column = between_match.group(1).strip()
            low = self._parse_value(between_match.group(2).strip())
            high = self._parse_value(between_match.group(3).strip())
            return {'op': 'BETWEEN', 'left': column, 'right': (low, high)}
        
        # Special handling for IN: "status IN ('active', 'pending')"
        in_match = re.match(r'(.+?)\s+IN\s+\((.+)\)', expr, re.IGNORECASE)
        if in_match:
            column = in_match.group(1).strip()
            values_str = in_match.group(2)
            # Parse comma-separated values
            values = []
            current_value = ""
            in_quotes = False
            quote_char = None
            
            for char in values_str:
                if char in ('"', "'"):
                    if not in_quotes:
                        in_quotes = True
                        quote_char = char
                    elif char == quote_char:
                        in_quotes = False
                        quote_char = None
                    current_value += char
                elif char == ',' and not in_quotes:
                    values.append(self._parse_value(current_value.strip()))
                    current_value = ""
                else:
                    current_value += char
            
            if current_value.strip():
                values.append(self._parse_value(current_value.strip()))
            
            return {'op': 'IN', 'left': column, 'right': values}
        
        # Regular comparison operators
        for op in self._comparison_operators:
            if op in ['LIKE', 'IN', 'BETWEEN']:
                # These are handled specially above or with word boundaries
                pattern = r'(.+?)\s+' + op + r'\s+(.+)'
                match = re.match(pattern, expr, re.IGNORECASE)
                if match:
                    return {
                        'op': op.upper(),
                        'left': match.group(1).strip(),
                        'right': self._parse_value(match.group(2).strip())
                    }
            else:
                # Symbol operators like =, <, >, etc.
                if op in expr:
                    # Find the operator position (not inside quotes)
                    pos = self._find_operator_position(expr, op)
                    if pos >= 0:
                        left = expr[:pos].strip()
                        right = expr[pos + len(op):].strip()
                        return {
                            'op': op,
                            'left': left,
                            'right': self._parse_value(right)
                        }
        
        raise WhereClauseError(f"Invalid comparison expression: {expr}")
    
    def _find_operator_position(self, expr: str, operator: str) -> int:
        """Find position of operator outside of quotes."""
        in_quotes = False
        quote_char = None
        
        for i in range(len(expr) - len(operator) + 1):
            char = expr[i]
            
            # Handle quotes
            if char in ('"', "'"):
                if not in_quotes:
                    in_quotes = True
                    quote_char = char
                elif char == quote_char:
                    in_quotes = False
                    quote_char = None
            
            # Check for operator outside quotes
            if not in_quotes and expr[i:i+len(operator)] == operator:
                return i
        
        return -1
    
    def _parse_value(self, value_str: str) -> Any:
        """
        Parse a value string, handling quotes and NULL.
        
        Args:
            value_str: Value string (e.g., "'John'", "123", "NULL")
            
        Returns:
            Parsed value (str, int, float, or None)
        """
        value_str = value_str.strip()
        
        # Handle NULL
        if value_str.upper() == 'NULL':
            return None
        
        # Handle quoted strings
        if (value_str.startswith("'") and value_str.endswith("'")) or \
           (value_str.startswith('"') and value_str.endswith('"')):
            return value_str[1:-1]
        
        # Try to parse as number
        try:
            if '.' in value_str:
                return float(value_str)
            else:
                return int(value_str)
        except ValueError:
            # Return as string
            return value_str
    
    def _eval_expression(
        self,
        expr_tree: Dict,
        row: Dict,
        compiled_patterns: Optional[Dict[str, Any]] = None,
    ) -> Optional[bool]:
        """
        Evaluate an expression tree against a row.
        
        Args:
            expr_tree: Parsed expression tree
            row: Row dictionary
            compiled_patterns: Optional pre-compiled LIKE patterns
            
        Returns:
            True if row matches the expression, False otherwise
        """
        op = expr_tree['op']
        
        # Logical operators
        if op == 'AND':
            left = self._eval_expression(
                expr_tree['left'], row, compiled_patterns
            )
            if left is False:
                return False
            right = self._eval_expression(
                expr_tree['right'], row, compiled_patterns
            )
            if right is False:
                return False
            if left is None or right is None:
                return None
            return True
        
        if op == 'OR':
            left = self._eval_expression(
                expr_tree['left'], row, compiled_patterns
            )
            if left is True:
                return True
            right = self._eval_expression(
                expr_tree['right'], row, compiled_patterns
            )
            if right is True:
                return True
            if left is None or right is None:
                return None
            return False
        
        if op == 'NOT':
            value = self._eval_expression(
                expr_tree['expr'], row, compiled_patterns
            )
            return None if value is None else not value
        
        # Comparison operators
        return self._eval_comparison(expr_tree, row, compiled_patterns)
    
    def _eval_comparison(
        self,
        expr: Dict,
        row: Dict,
        compiled_patterns: Optional[Dict[str, Any]] = None,
    ) -> Optional[bool]:
        """
        Evaluate a comparison expression against a row.
        
        Args:
            expr: Comparison expression dict
            row: Row dictionary
            compiled_patterns: Optional pre-compiled LIKE patterns
            
        Returns:
            True if comparison is true, False otherwise
        """
        op = expr['op']
        column = expr['left']
        value = expr.get('right')
        
        # Handle table-qualified column names
        column_name = column.split('.')[-1] if '.' in column else column
        
        # Get the actual row value
        # Try both prefixed and non-prefixed versions
        prefixed_column = f"{self.table}.{column_name}"
        if prefixed_column in row:
            row_value = row[prefixed_column]
        elif column in row:
            row_value = row[column]
        elif column_name in row:
            row_value = row[column_name]
        else:
            # Column not found
            return False

        if op == 'IS NULL':
            return row_value is None
        if op == 'IS NOT NULL':
            return row_value is not None
        
        # Get column metadata for type casting
        try:
            col_metadata = self._get_column_metadata(self.table, column_name)
            col_type = col_metadata['type']
        except Exception:
            # If we can't get metadata, proceed without type casting
            col_type = None
        
        # Handle different operators
        if op == '=':
            return self._compare_equal(row_value, value, col_type, column_name)
        
        elif op in ('!=', '<>'):
            equal = self._compare_equal(
                row_value, value, col_type, column_name
            )
            return None if equal is None else not equal
        
        elif op == '<':
            return self._compare_less_than(row_value, value, col_type, column_name)
        
        elif op == '>':
            return self._compare_greater_than(row_value, value, col_type, column_name)
        
        elif op == '<=':
            equal = self._compare_equal(row_value, value, col_type, column_name)
            less = self._compare_less_than(row_value, value, col_type, column_name)
            if equal is True:
                return True
            return less
        
        elif op == '>=':
            equal = self._compare_equal(row_value, value, col_type, column_name)
            greater = self._compare_greater_than(row_value, value, col_type, column_name)
            if equal is True:
                return True
            return greater
        
        elif op == 'LIKE':
            value = self._raw_value(value)
            # Use pre-compiled pattern if available
            pattern_key = f"{column}:{value}"
            if compiled_patterns and pattern_key in compiled_patterns:
                return self._compare_like_compiled(row_value, compiled_patterns[pattern_key])
            else:
                return self._compare_like(row_value, value)
        
        elif op == 'IN':
            return self._compare_in(row_value, value, col_type, column_name)
        
        elif op == 'BETWEEN':
            low, high = value
            return self._compare_between(row_value, low, high, col_type, column_name)
        
        else:
            raise WhereClauseError(f"Unsupported operator: {op}")
    
    def _compare_equal(self, row_value: Any, compare_value: Any, col_type: Optional[str], column_name: str) -> Optional[bool]:
        """Compare for equality with type awareness."""
        # Handle NULL comparisons
        raw_compare_value = self._raw_value(compare_value)
        if row_value is None or raw_compare_value is None:
            return None
        
        # Cast compare_value to match column type if possible
        if col_type:
            try:
                typed_value = self._cast_value(compare_value, col_type, column_name)
                return row_value == typed_value
            except Exception:
                pass
        
        # Fall back to direct comparison
        return row_value == raw_compare_value
    
    def _compare_less_than(self, row_value: Any, compare_value: Any, col_type: Optional[str], column_name: str) -> Optional[bool]:
        """Compare less than with type awareness."""
        # NULL is not less than anything
        if row_value is None or self._raw_value(compare_value) is None:
            return None
        
        # Cast and compare
        if col_type:
            try:
                typed_value = self._cast_value(compare_value, col_type, column_name)
                return row_value < typed_value
            except Exception:
                pass
        
        return row_value < self._raw_value(compare_value)
    
    def _compare_greater_than(self, row_value: Any, compare_value: Any, col_type: Optional[str], column_name: str) -> Optional[bool]:
        """Compare greater than with type awareness."""
        # NULL is not greater than anything
        if row_value is None or self._raw_value(compare_value) is None:
            return None
        
        # Cast and compare
        if col_type:
            try:
                typed_value = self._cast_value(compare_value, col_type, column_name)
                return row_value > typed_value
            except Exception:
                pass
        
        return row_value > self._raw_value(compare_value)
    
    def _compare_like(self, row_value: Any, pattern: str) -> Optional[bool]:
        """
        Compare using LIKE pattern matching.
        
        Supports SQL LIKE patterns:
        - % matches zero or more characters
        - _ matches exactly one character
        """
        if row_value is None or pattern is None:
            return None
        
        # Convert row value to string
        row_str = str(row_value)
        
        # Convert SQL LIKE pattern to regex
        regex_pattern = self._like_pattern_to_regex(pattern)
        
        return bool(re.match(regex_pattern, row_str, re.IGNORECASE))
    
    def _compare_like_compiled(self, row_value: Any, compiled_pattern: Any) -> Optional[bool]:
        """
        Compare using a pre-compiled LIKE regex pattern.
        
        Args:
            row_value: Value from the row
            compiled_pattern: Pre-compiled regex pattern
        
        Returns:
            True if value matches the pattern
        """
        if row_value is None:
            return None
        
        row_str = str(row_value)
        return bool(compiled_pattern.match(row_str))
    
    def _like_pattern_to_regex(self, pattern: str) -> str:
        """
        Convert SQL LIKE pattern to regex pattern string.
        
        Args:
            pattern: SQL LIKE pattern (e.g., 'John%')
            
        Returns:
            Regex pattern string
        """
        # First replace % and _ with placeholders, then escape, then convert back
        pattern = pattern.replace('%', '\x00PERCENT\x00')  # Temporary placeholder
        pattern = pattern.replace('_', '\x00UNDERSCORE\x00')  # Temporary placeholder
        pattern = re.escape(pattern)  # Escape regex special characters
        pattern = pattern.replace('\x00PERCENT\x00', '.*')  # % -> .*
        pattern = pattern.replace('\x00UNDERSCORE\x00', '.')  # _ -> .
        pattern = '^' + pattern + '$'  # Anchor to match full string
        return pattern
    
    def pre_compile_like_patterns(self, where_ast: Dict) -> Dict[str, Any]:
        """
        Pre-compile all LIKE patterns in a WHERE clause AST.
        
        Args:
            where_ast: Parsed WHERE expression tree
            
        Returns:
            Dictionary mapping "column:pattern" to compiled regex
        """
        patterns = {}
        self._extract_like_patterns(where_ast, patterns)
        return patterns
    
    def _extract_like_patterns(self, expr_tree: Dict, patterns: Dict[str, Any]) -> None:
        """Recursively extract and compile LIKE patterns from expression tree."""
        if not isinstance(expr_tree, dict) or 'op' not in expr_tree:
            return
        
        op = expr_tree['op']
        
        # If this is a LIKE comparison, compile the pattern
        if op == 'LIKE':
            column = expr_tree['left']
            pattern_str = expr_tree['right']
            if not isinstance(pattern_str, str):
                return
            pattern_key = f"{column}:{pattern_str}"
            
            if pattern_key not in patterns:
                regex_pattern = self._like_pattern_to_regex(pattern_str)
                patterns[pattern_key] = re.compile(regex_pattern, re.IGNORECASE)
        
        # Recursively process logical operators
        elif op in ('AND', 'OR'):
            self._extract_like_patterns(expr_tree['left'], patterns)
            self._extract_like_patterns(expr_tree['right'], patterns)
        elif op == 'NOT':
            self._extract_like_patterns(expr_tree['expr'], patterns)
    
    def _compare_in(self, row_value: Any, values: List[Any], col_type: Optional[str], column_name: str) -> Optional[bool]:
        """Compare if row value is in a list of values."""
        raw_values = [self._raw_value(value) for value in values]
        if row_value is None:
            return None

        has_null = None in raw_values
        
        # Cast values to proper type and check membership
        if col_type:
            try:
                typed_values = [
                    self._cast_value(value, col_type, column_name)
                    for value, raw_value in zip(values, raw_values)
                    if raw_value is not None
                ]
                if row_value in typed_values:
                    return True
                return None if has_null else False
            except Exception:
                pass
        
        if row_value in raw_values:
            return True
        return None if has_null else False
    
    def _compare_between(self, row_value: Any, low: Any, high: Any, col_type: Optional[str], column_name: str) -> Optional[bool]:
        """Compare if row value is between low and high (inclusive)."""
        # NULL is not between anything
        if (
            row_value is None
            or self._raw_value(low) is None
            or self._raw_value(high) is None
        ):
            return None
        
        # Cast and compare
        if col_type:
            try:
                typed_low = self._cast_value(low, col_type, column_name)
                typed_high = self._cast_value(high, col_type, column_name)
                return typed_low <= row_value <= typed_high
            except Exception:
                pass
        
        return self._raw_value(low) <= row_value <= self._raw_value(high)

    @staticmethod
    def _raw_value(value: Any) -> Any:
        if isinstance(value, BoundParameterExpression):
            return value.value
        return value
