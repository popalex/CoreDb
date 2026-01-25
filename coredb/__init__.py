"""
CoreDb - An in-memory SQL database with MessagePack persistence.
"""

from coredb.database import Database
from coredb.result import QueryResult

__all__ = ['Database', 'QueryResult']
