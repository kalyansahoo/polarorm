"""Migration operations — each op knows how to render SQL and mutate MigrationState."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from polarorm.migration.state import MigrationState


# ------------------------------------------------------------------ #
# Base
# ------------------------------------------------------------------ #

class Operation:
    """Base class for all migration operations."""

    def to_sql(self, dialect: str = "postgres") -> str:
        raise NotImplementedError

    def apply_to_state(self, state: "MigrationState") -> None:
        raise NotImplementedError

    def describe(self) -> str:
        return repr(self)


# ------------------------------------------------------------------ #
# Table-level ops
# ------------------------------------------------------------------ #

@dataclass
class CreateTable(Operation):
    table_name: str
    columns: list[dict]     # list of ColumnSnapshot-like dicts
    primary_key: str = "id"
    foreign_keys: list[dict] = field(default_factory=list)

    def to_sql(self, dialect: str = "postgres") -> str:
        col_parts: list[str] = []
        for col in self.columns:
            null_str = "" if col.get("nullable", True) else " NOT NULL"
            unique_str = " UNIQUE" if col.get("unique") and not col.get("primary_key") else ""
            default_str = f" DEFAULT {col['default']}" if col.get("default") is not None else ""
            col_parts.append(
                f'  "{col["name"]}" {col["sql_type"]}{null_str}{unique_str}{default_str}'
            )
        col_parts.append(f'  PRIMARY KEY ("{self.primary_key}")')
        for fk in self.foreign_keys:
            col_parts.append(
                f'  FOREIGN KEY ("{fk["column"]}")'
                f' REFERENCES "{fk["ref_table"]}" ("{fk["ref_column"]}")'
                f' ON DELETE {fk.get("on_delete", "CASCADE")}'
            )
        cols_sql = ",\n".join(col_parts)
        return f'CREATE TABLE IF NOT EXISTS "{self.table_name}" (\n{cols_sql}\n);'

    def apply_to_state(self, state: "MigrationState") -> None:
        from polarorm.migration.state import TableSnapshot, ColumnSnapshot
        cols = {}
        for col in self.columns:
            cols[col["name"]] = ColumnSnapshot(
                name=col["name"],
                sql_type=col["sql_type"],
                nullable=col.get("nullable", True),
                unique=col.get("unique", False),
                primary_key=col.get("primary_key", False),
                default=col.get("default"),
                fk_table=col.get("fk_table"),
                fk_column=col.get("fk_column"),
                fk_on_delete=col.get("fk_on_delete"),
            )
        state.tables[self.table_name] = TableSnapshot(name=self.table_name, columns=cols)

    def describe(self) -> str:
        return f"CreateTable({self.table_name!r})"


@dataclass
class DropTable(Operation):
    table_name: str

    def to_sql(self, dialect: str = "postgres") -> str:
        return f'DROP TABLE IF EXISTS "{self.table_name}" CASCADE;'

    def apply_to_state(self, state: "MigrationState") -> None:
        state.tables.pop(self.table_name, None)

    def describe(self) -> str:
        return f"DropTable({self.table_name!r})"


# ------------------------------------------------------------------ #
# Column-level ops
# ------------------------------------------------------------------ #

@dataclass
class AddColumn(Operation):
    table_name: str
    column_name: str
    sql_type: str
    nullable: bool = True
    default: str | None = None
    unique: bool = False

    def to_sql(self, dialect: str = "postgres") -> str:
        null_str = "" if self.nullable else " NOT NULL"
        default_str = f" DEFAULT {self.default}" if self.default is not None else ""
        unique_str = " UNIQUE" if self.unique else ""
        return (
            f'ALTER TABLE "{self.table_name}" '
            f'ADD COLUMN "{self.column_name}" {self.sql_type}{null_str}{default_str}{unique_str};'
        )

    def apply_to_state(self, state: "MigrationState") -> None:
        from polarorm.migration.state import ColumnSnapshot
        table = state.tables.get(self.table_name)
        if table is None:
            return
        table.columns[self.column_name] = ColumnSnapshot(
            name=self.column_name,
            sql_type=self.sql_type,
            nullable=self.nullable,
            unique=self.unique,
            primary_key=False,
            default=self.default,
        )

    def describe(self) -> str:
        return f"AddColumn({self.table_name!r}, {self.column_name!r})"


@dataclass
class DropColumn(Operation):
    table_name: str
    column_name: str

    def to_sql(self, dialect: str = "postgres") -> str:
        return (
            f'ALTER TABLE "{self.table_name}" '
            f'DROP COLUMN IF EXISTS "{self.column_name}" CASCADE;'
        )

    def apply_to_state(self, state: "MigrationState") -> None:
        table = state.tables.get(self.table_name)
        if table:
            table.columns.pop(self.column_name, None)

    def describe(self) -> str:
        return f"DropColumn({self.table_name!r}, {self.column_name!r})"


@dataclass
class AlterColumn(Operation):
    """Change the type or nullability of an existing column."""
    table_name: str
    column_name: str
    new_sql_type: str | None = None
    new_nullable: bool | None = None

    def to_sql(self, dialect: str = "postgres") -> str:
        stmts = []
        if self.new_sql_type:
            stmts.append(
                f'ALTER TABLE "{self.table_name}" '
                f'ALTER COLUMN "{self.column_name}" TYPE {self.new_sql_type};'
            )
        if self.new_nullable is not None:
            clause = "DROP NOT NULL" if self.new_nullable else "SET NOT NULL"
            stmts.append(
                f'ALTER TABLE "{self.table_name}" '
                f'ALTER COLUMN "{self.column_name}" {clause};'
            )
        return "\n".join(stmts)

    def apply_to_state(self, state: "MigrationState") -> None:
        table = state.tables.get(self.table_name)
        if table is None:
            return
        col = table.columns.get(self.column_name)
        if col is None:
            return
        if self.new_sql_type:
            col.sql_type = self.new_sql_type
        if self.new_nullable is not None:
            col.nullable = self.new_nullable

    def describe(self) -> str:
        return f"AlterColumn({self.table_name!r}, {self.column_name!r})"


# ------------------------------------------------------------------ #
# Index ops
# ------------------------------------------------------------------ #

@dataclass
class AddIndex(Operation):
    table_name: str
    columns: list[str]
    unique: bool = False
    index_name: str = ""

    def _name(self) -> str:
        if self.index_name:
            return self.index_name
        cols = "_".join(self.columns)
        prefix = "uidx" if self.unique else "idx"
        return f"{prefix}_{self.table_name}_{cols}"

    def to_sql(self, dialect: str = "postgres") -> str:
        unique = "UNIQUE " if self.unique else ""
        cols = ", ".join(f'"{c}"' for c in self.columns)
        return (
            f'CREATE {unique}INDEX IF NOT EXISTS "{self._name()}" '
            f'ON "{self.table_name}" ({cols});'
        )

    def apply_to_state(self, state: "MigrationState") -> None:
        from polarorm.migration.state import IndexSnapshot
        table = state.tables.get(self.table_name)
        if table:
            table.indexes.append(
                IndexSnapshot(name=self._name(), columns=self.columns, unique=self.unique)
            )

    def describe(self) -> str:
        return f"AddIndex({self.table_name!r}, {self.columns!r})"


@dataclass
class DropIndex(Operation):
    index_name: str

    def to_sql(self, dialect: str = "postgres") -> str:
        return f'DROP INDEX IF EXISTS "{self.index_name}";'

    def apply_to_state(self, state: "MigrationState") -> None:
        for table in state.tables.values():
            table.indexes = [i for i in table.indexes if i.name != self.index_name]

    def describe(self) -> str:
        return f"DropIndex({self.index_name!r})"


# ------------------------------------------------------------------ #
# Foreign key ops
# ------------------------------------------------------------------ #

@dataclass
class AddForeignKey(Operation):
    table_name: str
    column_name: str
    ref_table: str
    ref_column: str
    on_delete: str = "CASCADE"
    constraint_name: str = ""

    def _name(self) -> str:
        return self.constraint_name or f"fk_{self.table_name}_{self.column_name}"

    def to_sql(self, dialect: str = "postgres") -> str:
        return (
            f'ALTER TABLE "{self.table_name}" '
            f'ADD CONSTRAINT "{self._name()}" '
            f'FOREIGN KEY ("{self.column_name}") '
            f'REFERENCES "{self.ref_table}" ("{self.ref_column}") '
            f'ON DELETE {self.on_delete};'
        )

    def apply_to_state(self, state: "MigrationState") -> None:
        table = state.tables.get(self.table_name)
        if table is None:
            return
        col = table.columns.get(self.column_name)
        if col:
            col.fk_table = self.ref_table
            col.fk_column = self.ref_column
            col.fk_on_delete = self.on_delete

    def describe(self) -> str:
        return f"AddForeignKey({self.table_name!r}.{self.column_name!r} → {self.ref_table!r})"
