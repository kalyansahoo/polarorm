"""Tests for field definitions and type inference."""
from __future__ import annotations

import pytest

from polarorm.fields import (
    AutoField,
    Field,
    FieldType,
    ForeignKeyField,
    MISSING,
    field_from_annotation,
)


def test_field_defaults():
    f = Field()
    assert f.nullable is True
    assert f.primary_key is False
    assert f.unique is False
    assert f.default is MISSING


def test_auto_field_is_pk():
    f = AutoField()
    assert f.primary_key is True
    assert f.nullable is False
    assert f.sql_type() == "BIGSERIAL"


def test_field_from_annotation_int():
    f = field_from_annotation(int, None)
    assert f.dtype == FieldType.INT


def test_field_from_annotation_str():
    f = field_from_annotation(str, None)
    assert f.dtype == FieldType.TEXT


def test_field_from_annotation_inherits_meta():
    meta = Field(nullable=False, unique=True)
    f = field_from_annotation(str, meta)
    assert f.dtype == FieldType.TEXT
    assert f.nullable is False
    assert f.unique is True


def test_field_from_annotation_unknown_type():
    with pytest.raises(TypeError, match="Cannot infer FieldType"):
        field_from_annotation(list, None)


def test_fk_field_sql_type():
    class Dummy:
        pass

    fk = ForeignKeyField(to=Dummy, on_delete="SET NULL")
    assert fk.sql_type() == "BIGINT"
    assert fk.on_delete == "SET NULL"


def test_field_polars_dtype():
    f = Field(dtype=FieldType.TEXT)
    import polars as pl
    assert f.polars_dtype() == pl.String


def test_field_sql_type_map():
    mapping = {
        FieldType.INT: "INTEGER",
        FieldType.BIGINT: "BIGINT",
        FieldType.FLOAT: "DOUBLE PRECISION",
        FieldType.TEXT: "TEXT",
        FieldType.BOOL: "BOOLEAN",
        FieldType.UUID: "UUID",
    }
    for dtype, expected_sql in mapping.items():
        f = Field(dtype=dtype)
        assert f.sql_type() == expected_sql
