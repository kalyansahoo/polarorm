"""Compile Model definitions to SQL CREATE TABLE statements via sqlglot."""
from __future__ import annotations

from typing import TYPE_CHECKING

import sqlglot.expressions as exp
import sqlglot

from polarorm.fields import AutoField, ForeignKeyField, Field

if TYPE_CHECKING:
    from polarorm.model import Model


class SchemaCompiler:
    """Converts a Model class to a CREATE TABLE sqlglot expression."""

    def __init__(self, dialect: str = "postgres") -> None:
        self.dialect = dialect

    # ------------------------------------------------------------------ #
    # Public API
    # ------------------------------------------------------------------ #

    def model_to_create_table(self, model: type["Model"]) -> str:
        """Return a CREATE TABLE SQL string for *model*."""
        col_defs: list[exp.Expression] = []

        for field_name, f in model._meta.all_fields.items():
            col_defs.append(self._column_def(field_name, f))

        # Primary key constraint
        pk_name = model._meta.pk_field.name
        col_defs.append(
            exp.PrimaryKey(
                expressions=[exp.Column(this=exp.Identifier(this=pk_name))]
            )
        )

        # Foreign key constraints
        for fk_name, fk in model._meta.fk_fields.items():
            if fk.to is not None:
                ref_table = fk.to._meta.table_name
                ref_pk = fk.to._meta.pk_field.name
                col_defs.append(
                    exp.ForeignKey(
                        expressions=[exp.Identifier(this=fk_name)],
                        reference=exp.Reference(
                            this=exp.Table(this=exp.Identifier(this=ref_table)),
                            expressions=[exp.Identifier(this=ref_pk)],
                        ),
                        actions=[exp.var(f"ON DELETE {fk.on_delete}")],
                    )
                )

        create = exp.Create(
            this=exp.Schema(
                this=exp.Table(this=exp.Identifier(this=model._meta.table_name)),
                expressions=col_defs,
            ),
            kind="TABLE",
            exists=True,
        )
        return create.sql(dialect=self.dialect, pretty=True)

    def many_to_many_create_table(self, m2m_info: dict) -> str:
        """Return CREATE TABLE SQL for an auto-generated M2M through table."""
        through = m2m_info["table_name"]
        src_model: type["Model"] = m2m_info["source_model"]
        tgt_model: type["Model"] = m2m_info["target_model"]
        src_fk: str = m2m_info["source_fk"]
        tgt_fk: str = m2m_info["target_fk"]

        col_defs = [
            exp.ColumnDef(
                this=exp.Identifier(this=src_fk),
                kind=exp.DataType(this=exp.DataType.Type.BIGINT),
                constraints=[exp.ColumnConstraint(kind=exp.NotNullColumnConstraint())],
            ),
            exp.ColumnDef(
                this=exp.Identifier(this=tgt_fk),
                kind=exp.DataType(this=exp.DataType.Type.BIGINT),
                constraints=[exp.ColumnConstraint(kind=exp.NotNullColumnConstraint())],
            ),
            exp.PrimaryKey(
                expressions=[
                    exp.Column(this=exp.Identifier(this=src_fk)),
                    exp.Column(this=exp.Identifier(this=tgt_fk)),
                ]
            ),
            exp.ForeignKey(
                expressions=[exp.Identifier(this=src_fk)],
                reference=exp.Reference(
                    this=exp.Table(this=exp.Identifier(this=src_model._meta.table_name)),
                    expressions=[exp.Identifier(this=src_model._meta.pk_field.name)],
                ),
                actions=[exp.var("ON DELETE CASCADE")],
            ),
            exp.ForeignKey(
                expressions=[exp.Identifier(this=tgt_fk)],
                reference=exp.Reference(
                    this=exp.Table(this=exp.Identifier(this=tgt_model._meta.table_name)),
                    expressions=[exp.Identifier(this=tgt_model._meta.pk_field.name)],
                ),
                actions=[exp.var("ON DELETE CASCADE")],
            ),
        ]

        create = exp.Create(
            this=exp.Schema(
                this=exp.Table(this=exp.Identifier(this=through)),
                expressions=col_defs,
            ),
            kind="TABLE",
            exists=True,
        )
        return create.sql(dialect=self.dialect, pretty=True)

    # ------------------------------------------------------------------ #
    # Private helpers
    # ------------------------------------------------------------------ #

    def _column_def(self, name: str, f: Field) -> exp.ColumnDef:
        constraints: list[exp.Expression] = []

        if isinstance(f, AutoField):
            # BIGSERIAL handles NOT NULL automatically
            data_type = exp.DataType(this=exp.DataType.Type.BIGSERIAL)
        elif isinstance(f, ForeignKeyField):
            data_type = exp.DataType(this=exp.DataType.Type.BIGINT)
        else:
            data_type = self._sql_data_type(f)

        if not f.nullable and not isinstance(f, AutoField):
            constraints.append(
                exp.ColumnConstraint(kind=exp.NotNullColumnConstraint())
            )

        if f.unique and not f.primary_key:
            constraints.append(
                exp.ColumnConstraint(kind=exp.UniqueColumnConstraint())
            )

        if f.default is not None and not (hasattr(f, "__class__") and f.default.__class__.__name__ == "object"):
            from polarorm.fields import MISSING
            if f.default is not MISSING:
                constraints.append(
                    exp.ColumnConstraint(
                        kind=exp.DefaultColumnConstraint(
                            this=exp.Literal.string(str(f.default))
                            if isinstance(f.default, str)
                            else exp.Literal.number(f.default)
                        )
                    )
                )

        return exp.ColumnDef(
            this=exp.Identifier(this=name),
            kind=data_type,
            constraints=constraints,
        )

    def _sql_data_type(self, f: Field) -> exp.DataType:
        from polarorm.fields import FieldType
        mapping = {
            FieldType.INT: exp.DataType.Type.INT,
            FieldType.BIGINT: exp.DataType.Type.BIGINT,
            FieldType.FLOAT: exp.DataType.Type.DOUBLE,
            FieldType.TEXT: exp.DataType.Type.TEXT,
            FieldType.BOOL: exp.DataType.Type.BOOLEAN,
            FieldType.DATETIME: exp.DataType.Type.TIMESTAMPTZ,
            FieldType.DATE: exp.DataType.Type.DATE,
            FieldType.JSON: exp.DataType.Type.JSONB,
            FieldType.UUID: exp.DataType.Type.UUID,
            FieldType.BYTES: exp.DataType.Type.BINARY,
        }
        dtype = mapping.get(f.dtype, exp.DataType.Type.TEXT)
        return exp.DataType(this=dtype)
