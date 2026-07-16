"""
Type System for CoreDb.

Handles type casting, conversion, and validation across the database.
"""

import logging
from typing import Any, Dict

from ..exceptions import InvalidSQLStatementError
from ..sql_ast import BoundParameterExpression

logger = logging.getLogger(__name__)


class TypeSystem:
    """
    Centralized type system for casting and validating values.
    """
    
    def get_column_metadata(self, table: str, column: str, current_state: dict) -> dict:
        """
        Get metadata for a specific column.
        
        Args:
            table: Table name
            column: Column name
            current_state: Current database state
            
        Returns:
            Dictionary with column metadata (type, not_null, unique, primary_key)
            
        Raises:
            InvalidSQLStatementError: If table or column doesn't exist
        """
        if table not in current_state['tables']:
            raise InvalidSQLStatementError(f"Table {table} does not exist")
        
        for col_def in current_state['tables'][table]['columns']:
            if col_def['name'] == column:
                return col_def
        
        raise InvalidSQLStatementError(f"Column {column} does not exist in table {table}")

    def cast_value(self, value: Any, target_type: str, column_name: str = None) -> Any:
        """
        Cast a value to the specified type with proper validation.
        
        Args:
            value: The value to cast (can be string, int, float, bool, or None)
            target_type: Target type name ('int', 'float', 'str', 'bool')
            column_name: Optional column name for better error messages
            
        Returns:
            The value cast to the target type
            
        Raises:
            InvalidSQLStatementError: If the value cannot be cast to the target type
        """
        col_desc = f"column '{column_name}'" if column_name else "value"
        
        is_bound_parameter = isinstance(value, BoundParameterExpression)
        if is_bound_parameter:
            value = value.value

        # Handle NULL values
        if value is None:
            return None
        
        # Preserve bound strings exactly. Legacy direct values retain their
        # historical SQL-like NULL and quote normalization behavior.
        if (
            not is_bound_parameter
            and isinstance(value, str)
            and value.upper() == 'NULL'
        ):
            return None
        
        # Strip quotes from string values if present
        if isinstance(value, str) and not is_bound_parameter:
            value = value.strip().strip("'\"")
            # Re-check for NULL after stripping
            if value.upper() == 'NULL':
                return None
        
        # Perform type casting with validation
        try:
            if target_type == 'int':
                # Handle boolean to int conversion
                if isinstance(value, bool):
                    return int(value)
                # Handle empty string
                if isinstance(value, str) and value == '':
                    raise ValueError("Empty string cannot be converted to int")
                return int(value)
                
            elif target_type == 'float':
                # Handle boolean to float conversion
                if isinstance(value, bool):
                    return float(value)
                # Handle empty string
                if isinstance(value, str) and value == '':
                    raise ValueError("Empty string cannot be converted to float")
                return float(value)
                
            elif target_type == 'bool':
                # Handle various boolean representations
                if isinstance(value, bool):
                    return value
                if isinstance(value, (int, float)):
                    return bool(value)
                if isinstance(value, str):
                    value_lower = value.lower()
                    if value_lower in ('true', '1', 't', 'yes', 'y'):
                        return True
                    elif value_lower in ('false', '0', 'f', 'no', 'n', ''):
                        return False
                    else:
                        raise ValueError("invalid boolean representation")
                        
            elif target_type == 'str':
                # Everything can be converted to string
                if isinstance(value, bool):
                    return str(value).lower()
                return str(value)
                
            else:
                raise InvalidSQLStatementError(f"Unsupported type: {target_type}")
                
        except (ValueError, TypeError) as e:
            conversion_detail = (
                "Empty string; cannot" if value == "" else "Cannot"
            )
            raise InvalidSQLStatementError(
                f"{conversion_detail} convert {col_desc} value "
                f"to type {target_type}"
            ) from e
