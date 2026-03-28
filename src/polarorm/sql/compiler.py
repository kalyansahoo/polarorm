"""Compile a QueryBuilder to a SQL string via sqlglot."""
from __future__ import annotations

from typing import TYPE_CHECKING

import sqlglot
import sqlglot.expressions as exp

from polarorm.query.expressions import ExprTranslator, InMemoryForcedError

if TYPE_CHECKING:
    from polarorm.query.builder import QueryBuilder


class SQLCompiler:
    """Translate a QueryBuilder into a SQL SELECT statement."""

    def __init__(self, dialect: str = "postgres") -> None:
        self.dialect = dialect
        self._translator = ExprTranslator()

    def compile(self, qb: "QueryBuilder") -> tuple[str, bool]:
        """
        Return ``(sql_string, all_translated)``.

        *all_translated* is False when some filter expressions could not be
        converted to SQL (they'll be applied in-memory post-fetch instead).
        """
        table = qb._model._meta.table_name
        all_translated = True
        untranslatable_filters: list = []

        # --- SELECT columns ---
        if qb._select_fields:
            select_exprs = [
                exp.Column(this=exp.Identifier(this=f)) for f in qb._select_fields
            ]
        else:
            select_exprs = [exp.Star()]

        stmt = exp.select(*select_exprs).from_(exp.Table(this=exp.Identifier(this=table)))

        # --- JOINs ---
        for join in qb._joins:
            stmt = stmt.join(
                exp.Table(this=exp.Identifier(this=join.table)),
                on=exp.EQ(
                    this=self._col_ref(join.left_col),
                    expression=self._col_ref(join.right_col),
                ),
                join_type=join.kind,
            )

        # --- WHERE filters ---
        sql_filters: list[exp.Expression] = []
        for polars_expr in qb._filters:
            try:
                sql_expr = self._translator.translate(polars_expr)
                sql_filters.append(sql_expr)
            except InMemoryForcedError:
                all_translated = False
                untranslatable_filters.append(polars_expr)

        if sql_filters:
            combined = sql_filters[0]
            for f in sql_filters[1:]:
                combined = exp.And(this=combined, expression=f)
            stmt = stmt.where(combined)

        # --- ORDER BY ---
        for polars_expr in qb._order_by:
            try:
                sql_order = self._translator.translate(polars_expr)
                stmt = stmt.order_by(sql_order)
            except InMemoryForcedError:
                all_translated = False

        # --- LIMIT / OFFSET (only push down if all filters translated) ---
        if all_translated:
            if qb._limit is not None:
                stmt = stmt.limit(qb._limit)
            if qb._offset is not None:
                stmt = stmt.offset(qb._offset)

        sql = stmt.sql(dialect=self.dialect, pretty=False)
        return sql, all_translated

    def compile_count(self, qb: "QueryBuilder") -> str:
        """Compile a COUNT(*) query for the given QueryBuilder."""
        table = qb._model._meta.table_name
        stmt = (
            exp.select(exp.Count(this=exp.Star()))
            .from_(exp.Table(this=exp.Identifier(this=table)))
        )
        for polars_expr in qb._filters:
            try:
                sql_expr = self._translator.translate(polars_expr)
                stmt = stmt.where(sql_expr)
            except InMemoryForcedError:
                pass  # best-effort count
        return stmt.sql(dialect=self.dialect, pretty=False)

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    @staticmethod
    def _col_ref(dotted: str) -> exp.Column:
        """Parse 'table.column' or 'column' into a sqlglot Column."""
        parts = dotted.split(".", 1)
        if len(parts) == 2:
            return exp.Column(
                this=exp.Identifier(this=parts[1]),
                table=exp.Identifier(this=parts[0]),
            )
        return exp.Column(this=exp.Identifier(this=parts[0]))
