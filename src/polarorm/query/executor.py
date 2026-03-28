"""DBExecutor — central object that ties together pool + reader for a DB alias."""
from __future__ import annotations

from typing import Any

import polars as pl

from polarorm.connection.config import ConnectionConfig
from polarorm.connection.pool import AsyncPool
from polarorm.connection.reader import BulkReader

# Global registry of executors by alias
_executors: dict[str, "DBExecutor"] = {}


def register_executor(executor: "DBExecutor") -> None:
    _executors[executor.alias] = executor


def get_executor(alias: str = "default") -> "DBExecutor":
    if alias not in _executors:
        raise RuntimeError(
            f"No DBExecutor registered for alias {alias!r}. "
            "Did you configure polarorm_lifespan() in your FastAPI app?"
        )
    return _executors[alias]


class DBExecutor:
    """
    Combines AsyncPool (writes/DDL) and BulkReader (reads) for one DB alias.
    """

    def __init__(self, config: ConnectionConfig) -> None:
        self._config = config
        self.alias = config.alias
        self._pool = AsyncPool(config)
        self._reader = BulkReader(config)

    async def connect(self) -> None:
        await self._pool.connect()
        register_executor(self)

    async def disconnect(self) -> None:
        await self._pool.disconnect()
        _executors.pop(self.alias, None)

    # ------------------------------------------------------------------ #
    # Reads
    # ------------------------------------------------------------------ #

    def read_as_lazyframe(
        self,
        sql: str,
        partition_on: str | None = None,
        partition_num: int = 4,
    ) -> pl.LazyFrame:
        return self._reader.read(sql, partition_on=partition_on, partition_num=partition_num)

    async def estimate_row_count(self, table_name: str) -> int:
        """Fast row count estimate using pg_class stats."""
        sql = (
            "SELECT reltuples::bigint AS estimate "
            "FROM pg_class WHERE relname = $1"
        )
        val = await self._pool.fetchval(sql, table_name)
        return int(val or 0)

    # ------------------------------------------------------------------ #
    # Writes
    # ------------------------------------------------------------------ #

    async def insert(
        self,
        table: str,
        data: dict[str, Any],
        return_field: str = "id",
    ) -> Any:
        cols = list(data.keys())
        placeholders = ", ".join(f"${i+1}" for i in range(len(cols)))
        col_list = ", ".join(f'"{c}"' for c in cols)
        sql = (
            f'INSERT INTO "{table}" ({col_list}) '
            f"VALUES ({placeholders}) "
            f'RETURNING "{return_field}"'
        )
        return await self._pool.fetchval(sql, *data.values())

    async def update(
        self,
        table: str,
        data: dict[str, Any],
        where: dict[str, Any],
    ) -> None:
        set_parts = ", ".join(f'"{k}" = ${i+1}' for i, k in enumerate(data))
        offset = len(data)
        where_parts = " AND ".join(
            f'"{k}" = ${offset + i + 1}' for i, k in enumerate(where)
        )
        sql = f'UPDATE "{table}" SET {set_parts} WHERE {where_parts}'
        await self._pool.execute(sql, *data.values(), *where.values())

    async def delete(self, table: str, where: dict[str, Any]) -> None:
        where_parts = " AND ".join(
            f'"{k}" = ${i+1}' for i, k in enumerate(where)
        )
        sql = f'DELETE FROM "{table}" WHERE {where_parts}'
        await self._pool.execute(sql, *where.values())

    async def bulk_insert(self, table: str, rows: list[dict[str, Any]]) -> None:
        if not rows:
            return
        columns = list(rows[0].keys())
        records = [tuple(row[c] for c in columns) for row in rows]
        await self._pool.copy_records_to_table(table, records=records, columns=columns)

    # ------------------------------------------------------------------ #
    # DDL
    # ------------------------------------------------------------------ #

    async def execute_ddl(self, sql: str) -> None:
        await self._pool.execute_ddl(sql)

    async def execute_sql(self, sql: str, *args: Any) -> list[dict[str, Any]]:
        rows = await self._pool.fetch(sql, *args)
        return [dict(r) for r in rows]
