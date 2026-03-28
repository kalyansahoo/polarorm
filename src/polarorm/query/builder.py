"""
QueryBuilder — the central chainable query object.

All chain methods return a NEW QueryBuilder (immutable-ish design).
Terminal methods (collect, first, count, exists, lazy) are async and
trigger actual execution via ExecutionPlanner.
"""
from __future__ import annotations

import copy
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, Generic, TypeVar

import polars as pl

if TYPE_CHECKING:
    from polarorm.model import Model

M = TypeVar("M", bound="Model")


@dataclass
class JoinSpec:
    table: str
    left_col: str    # "table.column" or "column"
    right_col: str
    kind: str = "INNER"  # INNER | LEFT | RIGHT | FULL


class QueryBuilder(Generic[M]):
    """
    Lazy query builder.  No DB interaction occurs until a terminal
    method is awaited.

    Usage::

        df = await User.objects.filter(pl.col("age") > 18).collect()
        user = await User.objects.get(id=1)
        lf = await Post.objects.filter(pl.col("title").str.starts_with("A")).lazy()
    """

    def __init__(self, model: type[M]) -> None:
        self._model = model
        self._filters: list[pl.Expr] = []
        self._order_by: list[pl.Expr] = []
        self._limit: int | None = None
        self._offset: int | None = None
        self._select_fields: list[str] = []
        self._joins: list[JoinSpec] = []
        self._aggregations: list[pl.Expr] = []
        self._prefetch: list[str] = []

    # ------------------------------------------------------------------ #
    # Chain methods (return new QueryBuilder)
    # ------------------------------------------------------------------ #

    def filter(self, *exprs: pl.Expr) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._filters.extend(exprs)
        return qb

    def order_by(self, *exprs: pl.Expr) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._order_by.extend(exprs)
        return qb

    def limit(self, n: int) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._limit = n
        return qb

    def offset(self, n: int) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._offset = n
        return qb

    def select(self, *fields: str) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._select_fields = list(fields)
        return qb

    def annotate(self, *exprs: pl.Expr) -> "QueryBuilder[M]":
        """Add aggregation / window expressions (forces DB_QUERY path)."""
        qb = self._clone()
        qb._aggregations.extend(exprs)
        return qb

    def prefetch_related(self, *names: str) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._prefetch.extend(names)
        return qb

    def add_join(self, join: JoinSpec) -> "QueryBuilder[M]":
        qb = self._clone()
        qb._joins.append(join)
        return qb

    # ------------------------------------------------------------------ #
    # Terminal methods (async, trigger execution)
    # ------------------------------------------------------------------ #

    async def collect(self) -> pl.DataFrame:
        """Execute the query and return a Polars DataFrame."""
        lf = await self._execute_to_lazyframe()
        return lf.collect()

    async def lazy(self) -> pl.LazyFrame:
        """Execute the query and return a Polars LazyFrame (deferred collect)."""
        return await self._execute_to_lazyframe()

    async def first(self) -> "M | None":
        """Return the first result as a model instance, or None."""
        df = await self.limit(1).collect()
        if df.is_empty():
            return None
        return self._model(**df.row(0, named=True))

    async def count(self) -> int:
        """Return the number of matching rows."""
        from polarorm.sql.compiler import SQLCompiler
        from polarorm.query.executor import get_executor
        sql = SQLCompiler().compile_count(self)
        executor = get_executor(self._model._meta.db_alias)
        rows = await executor.execute_sql(sql)
        return int(rows[0].get("count", 0)) if rows else 0

    async def exists(self) -> bool:
        return await self.count() > 0

    async def delete(self) -> None:
        """Delete all rows matching the current filters."""
        from polarorm.sql.compiler import SQLCompiler
        from polarorm.query.executor import get_executor
        from polarorm.query.planner import get_cache

        # Build a DELETE ... WHERE SQL
        # We compile the WHERE clause via a SELECT, then swap DELETE
        import sqlglot.expressions as sexp
        import sqlglot

        table = self._model._meta.table_name
        compiler = SQLCompiler()
        where_parts = []
        from polarorm.query.expressions import ExprTranslator, InMemoryForcedError
        translator = ExprTranslator()
        for f in self._filters:
            try:
                where_parts.append(translator.translate(f))
            except InMemoryForcedError:
                pass  # best-effort

        if where_parts:
            combined = where_parts[0]
            for w in where_parts[1:]:
                combined = sexp.And(this=combined, expression=w)
            stmt = sexp.delete(sexp.Table(this=sexp.Identifier(this=table)))
            stmt = stmt.where(combined)
        else:
            stmt = sexp.delete(sexp.Table(this=sexp.Identifier(this=table)))

        sql = stmt.sql(dialect="postgres")
        executor = get_executor(self._model._meta.db_alias)
        await executor.execute_sql(sql)
        get_cache().invalidate(self._model.__name__)

    # ------------------------------------------------------------------ #
    # Internal execution
    # ------------------------------------------------------------------ #

    async def _execute_to_lazyframe(self) -> pl.LazyFrame:
        from polarorm.query.executor import get_executor
        from polarorm.query.planner import ExecutionPlanner, ExecutionStrategy, get_cache

        planner = ExecutionPlanner()
        plan = await planner.plan(self)

        executor = get_executor(self._model._meta.db_alias)

        if plan.strategy == ExecutionStrategy.DB_QUERY:
            assert plan.sql is not None
            lf = executor.read_as_lazyframe(plan.sql)
            return lf

        # IN_MEMORY path
        cache = get_cache()
        if plan.cached_lf is None:
            # Need to load the table first
            assert plan.sql is not None
            lf = executor.read_as_lazyframe(plan.sql)
            cache.set(self._model.__name__, lf)
        else:
            lf = plan.cached_lf

        # Apply residual filters in Polars
        for f in self._filters:
            lf = lf.filter(f)

        # Apply ordering
        if self._order_by:
            sort_exprs = []
            sort_desc = []
            for expr in self._order_by:
                # Check for descending marker
                sort_exprs.append(expr)
                sort_desc.append(False)
            lf = lf.sort(sort_exprs, descending=sort_desc)

        # Apply limit/offset
        if self._offset is not None:
            lf = lf.slice(self._offset, self._limit)
        elif self._limit is not None:
            lf = lf.head(self._limit)

        # Column selection
        if self._select_fields:
            lf = lf.select(self._select_fields)

        return lf

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _clone(self) -> "QueryBuilder[M]":
        qb = QueryBuilder(self._model)
        qb._filters = list(self._filters)
        qb._order_by = list(self._order_by)
        qb._limit = self._limit
        qb._offset = self._offset
        qb._select_fields = list(self._select_fields)
        qb._joins = list(self._joins)
        qb._aggregations = list(self._aggregations)
        qb._prefetch = list(self._prefetch)
        return qb

    def __repr__(self) -> str:
        return (
            f"<QueryBuilder model={self._model.__name__} "
            f"filters={len(self._filters)} joins={len(self._joins)}>"
        )
