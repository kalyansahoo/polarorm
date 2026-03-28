"""
ExecutionPlanner — decides whether a query should hit the DB or run
entirely on an in-memory Polars LazyFrame cached from a previous fetch.

Decision tree (priority order):
  1. Has cross-model JOINs                 → DB_QUERY
  2. Has GROUP BY / window aggregations    → DB_QUERY
  3. FrameCache has a fresh entry          → IN_MEMORY
  4. Estimated table row count > threshold → DB_QUERY  (predicate push-down)
  5. Otherwise                             → load full table → cache → IN_MEMORY
"""
from __future__ import annotations

import time
from dataclasses import dataclass, field
from enum import Enum
from typing import TYPE_CHECKING

import polars as pl

if TYPE_CHECKING:
    from polarorm.query.builder import QueryBuilder


class ExecutionStrategy(str, Enum):
    IN_MEMORY = "in_memory"
    DB_QUERY = "db_query"


@dataclass
class ExecutionPlan:
    strategy: ExecutionStrategy
    reason: str
    # Populated for DB_QUERY
    sql: str | None = None
    all_translated: bool = True
    # Populated for IN_MEMORY
    cached_lf: pl.LazyFrame | None = None
    # Filters that could not be translated to SQL (applied in-memory)
    residual_filters: list = field(default_factory=list)


# ------------------------------------------------------------------ #
# FrameCache
# ------------------------------------------------------------------ #

@dataclass
class _CacheEntry:
    lf: pl.LazyFrame
    loaded_at: float


class FrameCache:
    """
    Simple in-process LRU-ish cache: model_name → (LazyFrame, timestamp).

    Not thread-safe by design; use one cache per asyncio task/request context
    for correctness in concurrent scenarios.
    """

    DEFAULT_TTL = 30.0  # seconds

    def __init__(self, maxsize: int = 256, ttl_seconds: float = DEFAULT_TTL) -> None:
        self._store: dict[str, _CacheEntry] = {}
        self._maxsize = maxsize
        self._ttl = ttl_seconds

    def get(self, model_name: str) -> pl.LazyFrame | None:
        entry = self._store.get(model_name)
        if entry is None:
            return None
        if time.monotonic() - entry.loaded_at > self._ttl:
            del self._store[model_name]
            return None
        return entry.lf

    def set(self, model_name: str, lf: pl.LazyFrame) -> None:
        if len(self._store) >= self._maxsize:
            # Evict oldest
            oldest = min(self._store, key=lambda k: self._store[k].loaded_at)
            del self._store[oldest]
        self._store[model_name] = _CacheEntry(lf=lf, loaded_at=time.monotonic())

    def invalidate(self, model_name: str) -> None:
        self._store.pop(model_name, None)

    def clear(self) -> None:
        self._store.clear()


# Global default cache (per-process; can be overridden per-request)
_default_cache = FrameCache()


def get_cache() -> FrameCache:
    return _default_cache


# ------------------------------------------------------------------ #
# Row count estimate cache
# ------------------------------------------------------------------ #

_row_count_cache: dict[str, tuple[int, float]] = {}
_ROW_COUNT_TTL = 60.0  # seconds


async def _get_row_estimate(table_name: str, db_alias: str) -> int:
    cached = _row_count_cache.get(table_name)
    if cached and (time.monotonic() - cached[1]) < _ROW_COUNT_TTL:
        return cached[0]
    from polarorm.query.executor import get_executor
    try:
        count = await get_executor(db_alias).estimate_row_count(table_name)
    except Exception:
        count = 0
    _row_count_cache[table_name] = (count, time.monotonic())
    return count


# ------------------------------------------------------------------ #
# ExecutionPlanner
# ------------------------------------------------------------------ #

COMPLEX_THRESHOLD_ROWS = 100_000


class ExecutionPlanner:
    """
    Given a QueryBuilder, decide whether to execute via SQL or in-memory Polars.
    """

    def __init__(
        self,
        cache: FrameCache | None = None,
        threshold: int = COMPLEX_THRESHOLD_ROWS,
    ) -> None:
        self._cache = cache or get_cache()
        self._threshold = threshold

    async def plan(self, qb: "QueryBuilder") -> ExecutionPlan:
        from polarorm.sql.compiler import SQLCompiler

        # Rule 1: JOINs → always DB
        if qb._joins:
            sql, all_translated = SQLCompiler().compile(qb)
            return ExecutionPlan(
                strategy=ExecutionStrategy.DB_QUERY,
                reason="Query contains JOINs",
                sql=sql,
                all_translated=all_translated,
            )

        # Rule 2: Aggregations → always DB
        if qb._aggregations:
            sql, all_translated = SQLCompiler().compile(qb)
            return ExecutionPlan(
                strategy=ExecutionStrategy.DB_QUERY,
                reason="Query contains aggregations",
                sql=sql,
                all_translated=all_translated,
            )

        # Rule 3: Fresh cache hit → IN_MEMORY
        model_name = qb._model.__name__
        cached_lf = self._cache.get(model_name)
        if cached_lf is not None:
            return ExecutionPlan(
                strategy=ExecutionStrategy.IN_MEMORY,
                reason="Cache hit",
                cached_lf=cached_lf,
                residual_filters=list(qb._filters),
            )

        # Rule 4: Large table → DB
        db_alias = qb._model._meta.db_alias
        estimate = await _get_row_estimate(qb._model._meta.table_name, db_alias)
        if estimate > self._threshold:
            sql, all_translated = SQLCompiler().compile(qb)
            return ExecutionPlan(
                strategy=ExecutionStrategy.DB_QUERY,
                reason=f"Table has ~{estimate} rows (threshold {self._threshold})",
                sql=sql,
                all_translated=all_translated,
            )

        # Rule 5: Small table → load fully into cache → IN_MEMORY
        full_sql = f'SELECT * FROM "{qb._model._meta.table_name}"'
        return ExecutionPlan(
            strategy=ExecutionStrategy.IN_MEMORY,
            reason=f"Small table (~{estimate} rows); loading into cache",
            sql=full_sql,  # used by executor to populate cache
            cached_lf=None,
            residual_filters=list(qb._filters),
        )
