"""MigrationRunner — apply pending migrations to the database."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from polarorm.migration.loader import LoadedMigration
    from polarorm.connection.pool import AsyncPool

MIGRATION_TABLE = "_polarorm_migrations"

CREATE_MIGRATION_TABLE = f"""
CREATE TABLE IF NOT EXISTS "{MIGRATION_TABLE}" (
  id         BIGSERIAL PRIMARY KEY,
  app_label  TEXT NOT NULL,
  name       TEXT NOT NULL,
  applied_at TIMESTAMP WITH TIME ZONE DEFAULT NOW(),
  UNIQUE (app_label, name)
);
"""


class MigrationRunner:
    """Applies migrations and tracks them in _polarorm_migrations."""

    def __init__(self, pool: "AsyncPool", dialect: str = "postgres") -> None:
        self._pool = pool
        self._dialect = dialect

    async def ensure_migration_table(self) -> None:
        await self._pool.execute_ddl(CREATE_MIGRATION_TABLE)

    async def applied_migrations(self) -> set[tuple[str, str]]:
        await self.ensure_migration_table()
        rows = await self._pool.fetch(
            f'SELECT app_label, name FROM "{MIGRATION_TABLE}"'
        )
        return {(r["app_label"], r["name"]) for r in rows}

    async def apply(
        self,
        migration: "LoadedMigration",
        fake: bool = False,
    ) -> None:
        """Apply one migration and record it."""
        if not fake:
            for op in migration.operations:
                sql = op.to_sql(dialect=self._dialect)
                for stmt in self._split_statements(sql):
                    if stmt.strip():
                        await self._pool.execute_ddl(stmt)

        await self._pool.execute(
            f'INSERT INTO "{MIGRATION_TABLE}" (app_label, name) VALUES ($1, $2)',
            migration.app_label,
            migration.name,
        )

    async def pending_migrations(
        self,
        all_migrations: list["LoadedMigration"],
    ) -> list["LoadedMigration"]:
        applied = await self.applied_migrations()
        return [m for m in all_migrations if m.key not in applied]

    def plan_sql(self, migrations: list["LoadedMigration"]) -> str:
        """Return the SQL that would be executed (for --plan flag)."""
        stmts = []
        for m in migrations:
            stmts.append(f"-- Migration: {m.app_label}.{m.name}")
            for op in m.operations:
                stmts.append(op.to_sql(dialect=self._dialect))
        return "\n\n".join(stmts)

    @staticmethod
    def _split_statements(sql: str) -> list[str]:
        """Split a multi-statement SQL string on semicolons."""
        return [s.strip() for s in sql.split(";") if s.strip()]
