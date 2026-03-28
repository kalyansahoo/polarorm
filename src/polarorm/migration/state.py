"""MigrationState — a serialisable snapshot of the current schema."""
from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from polarorm.model import Model


@dataclass
class ColumnSnapshot:
    name: str
    sql_type: str
    nullable: bool
    unique: bool
    primary_key: bool
    default: str | None = None
    fk_table: str | None = None       # referenced table (if FK)
    fk_column: str | None = None      # referenced column (if FK)
    fk_on_delete: str | None = None


@dataclass
class IndexSnapshot:
    name: str
    columns: list[str]
    unique: bool


@dataclass
class TableSnapshot:
    name: str
    columns: dict[str, ColumnSnapshot]
    indexes: list[IndexSnapshot] = field(default_factory=list)


@dataclass
class MigrationState:
    """Complete schema snapshot used by SchemaDiffer."""
    tables: dict[str, TableSnapshot] = field(default_factory=dict)

    # ------------------------------------------------------------------ #
    # Build from live ModelRegistry
    # ------------------------------------------------------------------ #

    @classmethod
    def from_registry(cls) -> "MigrationState":
        from polarorm.registry import registry
        state = cls()
        for model in registry.all():
            state.tables[model._meta.table_name] = _snapshot_model(model)
        return state

    # ------------------------------------------------------------------ #
    # Build by replaying migration history
    # ------------------------------------------------------------------ #

    @classmethod
    def from_migration_history(cls, operations_sequence: list) -> "MigrationState":
        """
        Replay a list of migration ops (in order) to reconstruct the schema
        as it existed after those migrations were applied.
        """
        state = cls()
        for op in operations_sequence:
            op.apply_to_state(state)
        return state

    def copy(self) -> "MigrationState":
        import copy
        return copy.deepcopy(self)


def _snapshot_model(model: type["Model"]) -> TableSnapshot:
    from polarorm.fields import AutoField, ForeignKeyField, MISSING

    cols: dict[str, ColumnSnapshot] = {}

    for col_name, f in model._meta.all_fields.items():
        default_val: str | None = None
        if hasattr(f, "default") and f.default is not MISSING and f.default is not None:
            default_val = str(f.default)

        if isinstance(f, ForeignKeyField):
            ref_table = f.to._meta.table_name if f.to else None
            ref_col = f.to._meta.pk_field.name if f.to else None
            cols[col_name] = ColumnSnapshot(
                name=col_name,
                sql_type=f.sql_type(),
                nullable=f.nullable,
                unique=f.unique,
                primary_key=False,
                default=default_val,
                fk_table=ref_table,
                fk_column=ref_col,
                fk_on_delete=f.on_delete,
            )
        elif isinstance(f, AutoField):
            cols[col_name] = ColumnSnapshot(
                name=col_name,
                sql_type="BIGSERIAL",
                nullable=False,
                unique=True,
                primary_key=True,
                default=None,
            )
        else:
            cols[col_name] = ColumnSnapshot(
                name=col_name,
                sql_type=f.sql_type(),
                nullable=f.nullable,
                unique=f.unique,
                primary_key=f.primary_key,
                default=default_val,
            )

    # Indexes for unique fields (non-PK)
    indexes: list[IndexSnapshot] = []
    for col_name, f in model._meta.all_fields.items():
        if f.index and not f.primary_key:
            idx_name = f"idx_{model._meta.table_name}_{col_name}"
            indexes.append(IndexSnapshot(name=idx_name, columns=[col_name], unique=f.unique))

    return TableSnapshot(
        name=model._meta.table_name,
        columns=cols,
        indexes=indexes,
    )
