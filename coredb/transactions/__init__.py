"""
Transactions package for CoreDb.

Handles transaction lifecycle and ACID properties.
"""

from .transaction_manager import TransactionManager

__all__ = ['TransactionManager']
