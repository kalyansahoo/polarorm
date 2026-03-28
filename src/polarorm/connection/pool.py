"""asyncpg connection pool wrapper for writes and DDL."""
from __future__ import annotations

from typing import Any

import asyncpg

from polarorm.connection.config import ConnectionConfig


class AsyncPool:
    """
    Thin wrapper around asyncpg.Pool that supports async context manager usage
    and lazy initialisation.
    """

    def __init__(self, config: ConnectionConfig) -> None:
        self._config = config
        self._pool: asyncpg.Pool | None = None

    async def connect(self) -> None:
        self._pool = await asyncpg.create_pool(
            self._config.asyncpg_dsn,
            min_size=self._config.min_pool_size,
            max_size=self._config.max_pool_size,
        )

    async def disconnect(self) -> None:
        if self._pool is not None:
            await self._pool.close()
            self._pool = None

    @property
    def pool(self) -> asyncpg.Pool:
        if self._pool is None:
            raise RuntimeError(
                "Database pool is not initialised. "
                "Call polarorm_lifespan() in your FastAPI app or "
                "await pool.connect() before using the ORM."
            )
        return self._pool

    async def execute(self, sql: str, *args: Any) -> str:
        async with self.pool.acquire() as conn:
            return await conn.execute(sql, *args)

    async def executemany(self, sql: str, args: list[tuple]) -> None:
        async with self.pool.acquire() as conn:
            await conn.executemany(sql, args)

    async def fetch(self, sql: str, *args: Any) -> list[asyncpg.Record]:
        async with self.pool.acquire() as conn:
            return await conn.fetch(sql, *args)

    async def fetchrow(self, sql: str, *args: Any) -> asyncpg.Record | None:
        async with self.pool.acquire() as conn:
            return await conn.fetchrow(sql, *args)

    async def fetchval(self, sql: str, *args: Any) -> Any:
        async with self.pool.acquire() as conn:
            return await conn.fetchval(sql, *args)

    async def copy_records_to_table(
        self,
        table_name: str,
        records: list[tuple],
        columns: list[str],
    ) -> None:
        async with self.pool.acquire() as conn:
            await conn.copy_records_to_table(
                table_name,
                records=records,
                columns=columns,
            )

    async def execute_ddl(self, sql: str) -> None:
        """Execute a DDL statement (CREATE TABLE, ALTER TABLE, etc.)."""
        async with self.pool.acquire() as conn:
            await conn.execute(sql)
