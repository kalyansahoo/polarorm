"""SchemaDiffer — compare two MigrationStates and emit a list of Operations."""
from __future__ import annotations

from typing import TYPE_CHECKING

from polarorm.migration import ops as migration_ops

if TYPE_CHECKING:
    from polarorm.migration.state import MigrationState, TableSnapshot


class SchemaDiffer:
    """
    Compare *old* (last applied migration state) with *new* (current model state)
    and return an ordered list of Operations to transition old → new.
    """

    def diff(
        self,
        old: "MigrationState",
        new: "MigrationState",
    ) -> list[migration_ops.Operation]:
        operations: list[migration_ops.Operation] = []

        old_tables = set(old.tables)
        new_tables = set(new.tables)

        # New tables
        for table_name in new_tables - old_tables:
            snap = new.tables[table_name]
            operations.append(self._create_table_op(table_name, snap))

        # Dropped tables
        for table_name in old_tables - new_tables:
            operations.append(migration_ops.DropTable(table_name=table_name))

        # Modified tables
        for table_name in old_tables & new_tables:
            operations.extend(
                self._diff_table(
                    old.tables[table_name],
                    new.tables[table_name],
                )
            )

        return operations

    # ------------------------------------------------------------------ #
    # Helpers
    # ------------------------------------------------------------------ #

    def _create_table_op(self, table_name: str, snap: "TableSnapshot") -> migration_ops.CreateTable:
        columns = []
        foreign_keys = []
        pk_col = None

        for col in snap.columns.values():
            col_dict = {
                "name": col.name,
                "sql_type": col.sql_type,
                "nullable": col.nullable,
                "unique": col.unique,
                "primary_key": col.primary_key,
                "default": col.default,
            }
            columns.append(col_dict)
            if col.primary_key:
                pk_col = col.name
            if col.fk_table:
                foreign_keys.append({
                    "column": col.name,
                    "ref_table": col.fk_table,
                    "ref_column": col.fk_column,
                    "on_delete": col.fk_on_delete or "CASCADE",
                })

        return migration_ops.CreateTable(
            table_name=table_name,
            columns=columns,
            primary_key=pk_col or "id",
            foreign_keys=foreign_keys,
        )

    def _diff_table(
        self,
        old: "TableSnapshot",
        new: "TableSnapshot",
    ) -> list[migration_ops.Operation]:
        ops_list: list[migration_ops.Operation] = []

        old_cols = set(old.columns)
        new_cols = set(new.columns)

        # Added columns
        for col_name in new_cols - old_cols:
            col = new.columns[col_name]
            ops_list.append(migration_ops.AddColumn(
                table_name=new.name,
                column_name=col_name,
                sql_type=col.sql_type,
                nullable=col.nullable,
                default=col.default,
                unique=col.unique,
            ))
            if col.fk_table:
                ops_list.append(migration_ops.AddForeignKey(
                    table_name=new.name,
                    column_name=col_name,
                    ref_table=col.fk_table,
                    ref_column=col.fk_column or "id",
                    on_delete=col.fk_on_delete or "CASCADE",
                ))

        # Dropped columns
        for col_name in old_cols - new_cols:
            ops_list.append(migration_ops.DropColumn(
                table_name=new.name,
                column_name=col_name,
            ))

        # Modified columns
        for col_name in old_cols & new_cols:
            old_col = old.columns[col_name]
            new_col = new.columns[col_name]
            if old_col.sql_type != new_col.sql_type or old_col.nullable != new_col.nullable:
                ops_list.append(migration_ops.AlterColumn(
                    table_name=new.name,
                    column_name=col_name,
                    new_sql_type=new_col.sql_type if old_col.sql_type != new_col.sql_type else None,
                    new_nullable=new_col.nullable if old_col.nullable != new_col.nullable else None,
                ))

        # Indexes
        old_idx_names = {i.name for i in old.indexes}
        new_idx_names = {i.name for i in new.indexes}

        for idx in new.indexes:
            if idx.name not in old_idx_names:
                ops_list.append(migration_ops.AddIndex(
                    table_name=new.name,
                    columns=idx.columns,
                    unique=idx.unique,
                    index_name=idx.name,
                ))

        for idx in old.indexes:
            if idx.name not in new_idx_names:
                ops_list.append(migration_ops.DropIndex(index_name=idx.name))

        return ops_list
