"""
Query Plan Cache for CoreDb.

This module provides an LRU cache for query plans with automatic invalidation
on schema changes.
"""

import logging
from collections import OrderedDict
from typing import Optional

from coredb.config import DEFAULT_QUERY_CACHE_SIZE
from coredb.query_plan import QueryPlan
from coredb.sql_diagnostics import sql_fingerprint

logger = logging.getLogger(__name__)


class QueryPlanCache:
    """
    LRU cache for query execution plans.
    
    Caches parsed query plans keyed by normalized SQL + schema version.
    Automatically invalidates all cached plans when schema changes (DDL operations).
    
    Attributes:
        max_size: Maximum number of plans to cache
        _cache: Ordered dictionary storing (sql, schema_version) -> QueryPlan
        _schema_version: Current schema version (incremented on DDL)
        _hits: Cache hit counter
        _misses: Cache miss counter
    """
    
    def __init__(self, max_size: int = DEFAULT_QUERY_CACHE_SIZE):
        """
        Initialize the query plan cache.
        
        Args:
            max_size: Maximum number of cached plans (default 256)
        """
        self._cache: OrderedDict[tuple, QueryPlan] = OrderedDict()
        self._max_size = max_size
        self._schema_version = 0
        self._hits = 0
        self._misses = 0
    
    def get(self, sql: str) -> Optional[QueryPlan]:
        """
        Get a cached query plan.
        
        Args:
            sql: SQL query string
            
        Returns:
            Cached QueryPlan if found, None otherwise
        """
        normalized = self._normalize_sql(sql)
        cache_key = (normalized, self._schema_version)
        
        if cache_key in self._cache:
            self._hits += 1
            self._cache.move_to_end(cache_key)
            logger.debug(
                "Query plan cache HIT [fingerprint=%s]",
                sql_fingerprint(normalized),
            )
            return self._cache[cache_key]
        
        self._misses += 1
        logger.debug(
            "Query plan cache MISS [fingerprint=%s]",
            sql_fingerprint(normalized),
        )
        return None
    
    def put(self, sql: str, plan: QueryPlan) -> None:
        """
        Add a query plan to the cache.
        
        Args:
            sql: SQL query string
            plan: Query execution plan
        """
        normalized = self._normalize_sql(sql)
        cache_key = (normalized, self._schema_version)
        
        self._cache[cache_key] = plan
        
        # LRU eviction
        if len(self._cache) > self._max_size:
            evicted_key = next(iter(self._cache))
            self._cache.popitem(last=False)
            logger.debug(
                "Evicted query plan from cache (LRU) [fingerprint=%s]",
                sql_fingerprint(evicted_key[0]),
            )
    
    def invalidate_all(self) -> None:
        """
        Invalidate all cached plans.
        
        Called automatically when schema changes (CREATE/DROP TABLE/INDEX).
        Increments schema version, making all existing cache entries stale.
        """
        old_size = len(self._cache)
        self._cache.clear()
        self._schema_version += 1
        logger.info(f"Query plan cache invalidated (cleared {old_size} plans, "
                   f"schema version now {self._schema_version})")
    
    def increment_schema_version(self) -> None:
        """
        Increment schema version and clear cache.
        
        Alias for invalidate_all() for semantic clarity.
        """
        self.invalidate_all()
    
    def stats(self) -> dict:
        """
        Get cache statistics.
        
        Returns:
            Dictionary with cache metrics:
            - size: Current number of cached plans
            - max_size: Maximum cache capacity
            - hits: Number of cache hits
            - misses: Number of cache misses
            - hit_rate: Ratio of hits to total accesses
            - schema_version: Current schema version
        """
        total = self._hits + self._misses
        hit_rate = self._hits / total if total > 0 else 0.0
        
        return {
            'size': len(self._cache),
            'max_size': self._max_size,
            'hits': self._hits,
            'misses': self._misses,
            'hit_rate': hit_rate,
            'schema_version': self._schema_version
        }
    
    def clear(self) -> None:
        """
        Clear the cache and reset statistics.
        
        Does NOT increment schema version (unlike invalidate_all).
        Used primarily for testing.
        """
        self._cache.clear()
        self._hits = 0
        self._misses = 0
        logger.debug("Query plan cache cleared")
    
    def _normalize_sql(self, sql: str) -> str:
        """Return a cache key without changing quoted values.

        Query plans currently contain bound literal values in their parsed
        WHERE AST. Until plans and values are separated, even keyword case or
        whitespace normalization can accidentally rewrite a quoted literal and
        alias two semantically different statements. Preserve the statement
        exactly apart from irrelevant surrounding whitespace.
        """
        return sql.strip()
    
    @property
    def schema_version(self) -> int:
        """Get current schema version."""
        return self._schema_version
