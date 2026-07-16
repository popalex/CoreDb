"""
Constraint Validation for CoreDb.

Handles validation of NOT NULL, UNIQUE, and PRIMARY KEY constraints.
"""

import logging
from typing import Any, Optional

from ..exceptions import IntegrityError, InvalidSQLStatementError

logger = logging.getLogger(__name__)


class ConstraintValidator:
    """
    Validates database constraints (NOT NULL, UNIQUE, PRIMARY KEY).
    """
    
    def __init__(self, type_system):
        """
        Initialize constraint validator.
        
        Args:
            type_system: TypeSystem instance for column metadata lookup
        """
        self.type_system = type_system
    
    def validate_constraints(self, table: str, column: str, value: Any, 
                           current_state: dict, is_insert: bool = True,
                           existing_row: dict = None) -> None:
        """
        Validate NOT NULL and UNIQUE constraints for a column value.
        
        Args:
            table: Table name
            column: Column name
            value: Value to validate
            current_state: Current database state
            is_insert: True if this is an insert operation, False for update
            existing_row: For updates, the row being updated (to exclude from unique check)
            
        Raises:
            InvalidSQLStatementError: If NOT NULL constraint is violated
            IntegrityError: If UNIQUE constraint is violated
        """
        col_metadata = self.type_system.get_column_metadata(table, column, current_state)
        
        # Check NOT NULL constraint
        if col_metadata['not_null'] and value is None:
            raise InvalidSQLStatementError(f"Column {column} cannot be NULL")
        
        # Check UNIQUE constraint
        if col_metadata['unique'] and value is not None:
            existing_values = [
                row[column] for row in current_state['tables'][table]['rows']
                if row is not existing_row  # Exclude current row for updates
            ]
            if value in existing_values:
                raise IntegrityError(
                    f"UNIQUE constraint violated for column {column}"
                )
    
    def validate_primary_key(self, table: str, pk_column: str, pk_value: Any,
                           current_state: dict, existing_row: dict = None) -> None:
        """
        Validate primary key constraint.
        
        Args:
            table: Table name
            pk_column: Primary key column name
            pk_value: Primary key value to validate
            current_state: Current database state
            existing_row: For updates, the row being updated (to exclude from PK check)
            
        Raises:
            IntegrityError: If primary key constraint is violated
        """
        if pk_value is None:
            raise IntegrityError(f"Primary key {pk_column} cannot be NULL")
        
        existing_pk_values = [
            row[pk_column] for row in current_state['tables'][table]['rows']
            if row is not existing_row  # Exclude current row for updates
        ]
        
        if pk_value in existing_pk_values:
            raise IntegrityError(
                f"Primary key violation in column {pk_column}"
            )

    def validate_table(self, table: str, current_state: dict) -> None:
        """Validate all row constraints against a complete candidate table."""
        table_data = current_state['tables'][table]
        rows = table_data['rows']

        for column in table_data['columns']:
            column_name = column['name']
            values = [row.get(column_name) for row in rows]
            if column.get('not_null') and any(value is None for value in values):
                raise InvalidSQLStatementError(f"Column {column_name} cannot be NULL")
            if column.get('unique'):
                non_null_values = [value for value in values if value is not None]
                if len(non_null_values) != len(set(non_null_values)):
                    raise IntegrityError(
                        f"UNIQUE constraint violated for column {column_name}"
                    )

        primary_key = current_state.get('primary_keys', {}).get(table)
        if primary_key is not None:
            primary_key_values = [row.get(primary_key) for row in rows]
            if any(value is None for value in primary_key_values):
                raise IntegrityError(f"Primary key {primary_key} cannot be NULL")
            if len(primary_key_values) != len(set(primary_key_values)):
                raise IntegrityError(
                    f"Primary key violation: duplicate value in column {primary_key}"
                )
