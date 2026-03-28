"""
ExprTranslator: converts a Polars expression to a sqlglot AST node.

Polars 1.x exposes expr.meta.serialize(format="json") which produces a
JSON representation of the expression tree.  We walk that tree and map
known node types to their sqlglot equivalents.

Unsupported nodes raise InMemoryForcedError, which tells ExecutionPlanner
to fall back to the IN_MEMORY strategy (load the full table and apply the
filter in Polars).
"""
from __future__ import annotations

import json
from typing import Any

import sqlglot.expressions as exp


class InMemoryForcedError(Exception):
    """Raised when an expression cannot be translated to SQL."""


class ExprTranslator:
    """Translate a Polars pl.Expr to a sqlglot Expression."""

    def translate(self, polars_expr) -> exp.Expression:
        """
        Entry point.  *polars_expr* is a ``pl.Expr`` instance.
        Returns a sqlglot Expression that can be embedded in a WHERE clause.
        """
        raw = polars_expr.meta.serialize(format="json")
        tree = json.loads(raw)
        return self._visit(tree)

    # ------------------------------------------------------------------ #
    # Visitor dispatch
    # ------------------------------------------------------------------ #

    def _visit(self, node: Any) -> exp.Expression:
        if isinstance(node, dict):
            if len(node) == 1:
                kind, payload = next(iter(node.items()))
                return self._dispatch(kind, payload)
            # Some nodes use a flat dict with a "type" key
            if "type" in node:
                return self._dispatch(node["type"], node)
        raise InMemoryForcedError(f"Cannot translate node: {node!r}")

    def _dispatch(self, kind: str, payload: Any) -> exp.Expression:
        handler = getattr(self, f"_handle_{kind.lower()}", None)
        if handler is None:
            raise InMemoryForcedError(
                f"No SQL translation for Polars expression node {kind!r}"
            )
        return handler(payload)

    # ------------------------------------------------------------------ #
    # Node handlers
    # ------------------------------------------------------------------ #

    def _handle_column(self, payload: Any) -> exp.Column:
        # payload: {"name": "age"} or {"name": "age", "table": "users"}
        name = payload.get("name") if isinstance(payload, dict) else str(payload)
        table = payload.get("table") if isinstance(payload, dict) else None
        col = exp.Column(this=exp.Identifier(this=name, quoted=False))
        if table:
            col = exp.Column(
                this=exp.Identifier(this=name, quoted=False),
                table=exp.Identifier(this=table, quoted=False),
            )
        return col

    def _handle_literal(self, payload: Any) -> exp.Expression:
        # payload: {"value": 42, "dtype": "Int64"} or just a scalar
        value = payload.get("value") if isinstance(payload, dict) else payload
        if isinstance(value, str):
            return exp.Literal.string(value)
        if isinstance(value, bool):
            return exp.Boolean(this=value)
        if value is None:
            return exp.Null()
        return exp.Literal.number(value)

    def _handle_binaryexpr(self, payload: dict) -> exp.Expression:
        op: str = payload.get("op", "")
        left = self._visit(payload["left"])
        right = self._visit(payload["right"])
        op_map = {
            "Eq": exp.EQ,
            "NotEq": exp.NEQ,
            "Lt": exp.LT,
            "LtEq": exp.LTE,
            "Gt": exp.GT,
            "GtEq": exp.GTE,
            "And": exp.And,
            "Or": exp.Or,
            "Plus": exp.Add,
            "Minus": exp.Sub,
            "Multiply": exp.Mul,
            "Divide": exp.Div,
            "Modulus": exp.Mod,
        }
        cls = op_map.get(op)
        if cls is None:
            raise InMemoryForcedError(f"Unsupported binary operator {op!r}")
        return cls(this=left, expression=right)

    def _handle_not(self, payload: Any) -> exp.Not:
        inner = self._visit(payload["expr"] if isinstance(payload, dict) else payload)
        return exp.Not(this=inner)

    def _handle_isnull(self, payload: Any) -> exp.Is:
        col = self._visit(payload["expr"] if isinstance(payload, dict) else payload)
        return exp.Is(this=col, expression=exp.Null())

    def _handle_isnotnull(self, payload: Any) -> exp.Is:
        col = self._visit(payload["expr"] if isinstance(payload, dict) else payload)
        return exp.Not(this=exp.Is(this=col, expression=exp.Null()))

    def _handle_isnan(self, payload: Any) -> exp.Anonymous:
        col = self._visit(payload["expr"] if isinstance(payload, dict) else payload)
        return exp.Anonymous(this="IS NAN", expressions=[col])

    def _handle_isin(self, payload: dict) -> exp.In:
        col = self._visit(payload["expr"])
        values = [self._visit(v) for v in payload["list"]]
        return exp.In(this=col, expressions=values)

    def _handle_between(self, payload: dict) -> exp.Between:
        col = self._visit(payload["expr"])
        low = self._visit(payload["low"])
        high = self._visit(payload["high"])
        return exp.Between(this=col, low=low, high=high)

    def _handle_cast(self, payload: dict) -> exp.Cast:
        inner = self._visit(payload["expr"])
        # We don't need to perfectly map dtype; just pass through
        raise InMemoryForcedError("CAST expressions fall back to in-memory processing")

    # String methods (fall back to in-memory for complex ones)
    def _handle_function(self, payload: dict) -> exp.Expression:
        fname: str = payload.get("function", "")
        args_raw = payload.get("input", [])
        args = [self._visit(a) for a in args_raw]

        simple_map = {
            "len": ("LENGTH", 1),
            "lower": ("LOWER", 1),
            "upper": ("UPPER", 1),
            "ltrim": ("LTRIM", 1),
            "rtrim": ("RTRIM", 1),
            "trim": ("TRIM", 1),
            "abs": ("ABS", 1),
            "ceil": ("CEIL", 1),
            "floor": ("FLOOR", 1),
            "round": ("ROUND", -1),
            "coalesce": ("COALESCE", -1),
        }
        if fname.lower() in simple_map:
            sql_name, arity = simple_map[fname.lower()]
            return exp.Anonymous(this=sql_name, expressions=args)

        # LIKE / ILIKE via str.contains
        if fname.lower() in ("contains", "str_contains"):
            col = args[0]
            pattern = args[1] if len(args) > 1 else exp.Literal.string("%")
            return exp.Like(this=col, expression=pattern)

        if fname.lower() in ("starts_with", "str_starts_with"):
            col = args[0]
            raw_pat = payload.get("input", [{}])[1]
            pat_val = raw_pat.get("Literal", {}).get("value", "") if isinstance(raw_pat, dict) else ""
            return exp.Like(this=col, expression=exp.Literal.string(f"{pat_val}%"))

        if fname.lower() in ("ends_with", "str_ends_with"):
            col = args[0]
            raw_pat = payload.get("input", [{}])[1]
            pat_val = raw_pat.get("Literal", {}).get("value", "") if isinstance(raw_pat, dict) else ""
            return exp.Like(this=col, expression=exp.Literal.string(f"%{pat_val}"))

        raise InMemoryForcedError(f"Function {fname!r} has no SQL equivalent; using in-memory")

    def _handle_alias(self, payload: dict) -> exp.Alias:
        inner = self._visit(payload["expr"])
        name = payload.get("name", "alias")
        return exp.Alias(this=inner, alias=exp.Identifier(this=name))

    def _handle_sort(self, payload: dict) -> exp.Ordered:
        col = self._visit(payload["expr"])
        descending = payload.get("descending", False)
        nulls_last = payload.get("nulls_last", True)
        return exp.Ordered(
            this=col,
            desc=descending,
            nulls_first=not nulls_last,
        )
