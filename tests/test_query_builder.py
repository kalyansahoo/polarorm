"""Tests for QueryBuilder (no live DB required)."""
from __future__ import annotations

from typing import Annotated
from unittest.mock import AsyncMock, patch

import polars as pl
import pytest

from polarorm.fields import Field
from polarorm.model import Model
from polarorm.query.builder import QueryBuilder, JoinSpec
from polarorm.sql.compiler import SQLCompiler


class Product(Model):
    id: int
    name: Annotated[str, Field(nullable=False)]
    price: float
    active: bool

    class Meta:
        table_name = "products"


def test_querybuilder_initial_state():
    qb = QueryBuilder(Product)
    assert qb._model is Product
    assert qb._filters == []
    assert qb._limit is None


def test_filter_returns_new_instance():
    qb = QueryBuilder(Product)
    qb2 = qb.filter(pl.col("price") > 10)
    assert qb is not qb2
    assert len(qb._filters) == 0
    assert len(qb2._filters) == 1


def test_chaining():
    qb = (
        QueryBuilder(Product)
        .filter(pl.col("active") == True)
        .order_by(pl.col("price"))
        .limit(5)
        .offset(10)
        .select("id", "name")
    )
    assert len(qb._filters) == 1
    assert len(qb._order_by) == 1
    assert qb._limit == 5
    assert qb._offset == 10
    assert qb._select_fields == ["id", "name"]


def test_add_join():
    qb = QueryBuilder(Product).add_join(
        JoinSpec(table="categories", left_col="products.category_id", right_col="categories.id")
    )
    assert len(qb._joins) == 1


def test_sql_compiler_simple_select():
    qb = QueryBuilder(Product)
    sql, _ = SQLCompiler().compile(qb)
    assert "products" in sql.lower()
    assert "SELECT" in sql.upper()


def test_sql_compiler_with_filter():
    qb = QueryBuilder(Product).filter(pl.col("price") > 10)
    sql, all_translated = SQLCompiler().compile(qb)
    assert "WHERE" in sql.upper()
    assert all_translated is True


def test_sql_compiler_with_limit():
    qb = QueryBuilder(Product).limit(5).offset(10)
    sql, _ = SQLCompiler().compile(qb)
    assert "5" in sql
    assert "10" in sql


def test_sql_compiler_count():
    qb = QueryBuilder(Product).filter(pl.col("active") == True)
    sql = SQLCompiler().compile_count(qb)
    assert "COUNT" in sql.upper()


def test_repr():
    qb = QueryBuilder(Product).filter(pl.col("id") == 1)
    r = repr(qb)
    assert "Product" in r
    assert "filters=1" in r


@pytest.mark.asyncio
async def test_collect_calls_planner(monkeypatch):
    """collect() should invoke ExecutionPlanner and executor."""
    import polars as pl
    from polarorm.query import planner as planner_mod
    from polarorm.query import executor as executor_mod
    from polarorm.query.planner import ExecutionPlan, ExecutionStrategy

    fake_df = pl.DataFrame({"id": [1], "name": ["Widget"], "price": [9.99], "active": [True]})
    fake_lf = fake_df.lazy()

    mock_plan = ExecutionPlan(
        strategy=ExecutionStrategy.DB_QUERY,
        reason="test",
        sql='SELECT * FROM "products"',
    )

    class MockPlanner:
        async def plan(self, qb):
            return mock_plan

    class MockExecutor:
        alias = "default"
        def read_as_lazyframe(self, sql, **kwargs):
            return fake_lf

    monkeypatch.setattr(planner_mod, "ExecutionPlanner", MockPlanner)
    monkeypatch.setattr(executor_mod, "_executors", {"default": MockExecutor()})

    qb = QueryBuilder(Product)
    result = await qb.collect()
    assert len(result) == 1
    assert result["name"][0] == "Widget"
