"""Field definitions for polarorm models."""
from __future__ import annotations

import enum
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

import polars as pl

if TYPE_CHECKING:
    from polarorm.model import Model

MISSING = object()


class FieldType(str, enum.Enum):
    INT = "INT"
    BIGINT = "BIGINT"
    FLOAT = "FLOAT"
    TEXT = "TEXT"
    BOOL = "BOOL"
    DATETIME = "DATETIME"
    DATE = "DATE"
    JSON = "JSON"
    UUID = "UUID"
    BYTES = "BYTES"


# Mapping from Python annotation types to FieldType
PY_TYPE_MAP: dict[type, FieldType] = {
    int: FieldType.INT,
    float: FieldType.FLOAT,
    str: FieldType.TEXT,
    bool: FieldType.BOOL,
    bytes: FieldType.BYTES,
}

# Mapping from FieldType to Polars dtype
POLARS_DTYPE_MAP: dict[FieldType, pl.DataType] = {
    FieldType.INT: pl.Int64,
    FieldType.BIGINT: pl.Int64,
    FieldType.FLOAT: pl.Float64,
    FieldType.TEXT: pl.String,
    FieldType.BOOL: pl.Boolean,
    FieldType.DATETIME: pl.Datetime,
    FieldType.DATE: pl.Date,
    FieldType.JSON: pl.String,
    FieldType.UUID: pl.String,
    FieldType.BYTES: pl.Binary,
}

# Mapping from FieldType to PostgreSQL SQL type
SQL_TYPE_MAP: dict[FieldType, str] = {
    FieldType.INT: "INTEGER",
    FieldType.BIGINT: "BIGINT",
    FieldType.FLOAT: "DOUBLE PRECISION",
    FieldType.TEXT: "TEXT",
    FieldType.BOOL: "BOOLEAN",
    FieldType.DATETIME: "TIMESTAMP WITH TIME ZONE",
    FieldType.DATE: "DATE",
    FieldType.JSON: "JSONB",
    FieldType.UUID: "UUID",
    FieldType.BYTES: "BYTEA",
}


@dataclass
class Field:
    """Descriptor metadata for a model column."""
    dtype: FieldType | None = None       # inferred from annotation if None
    nullable: bool = True
    default: Any = MISSING
    unique: bool = False
    index: bool = False
    primary_key: bool = False
    max_length: int | None = None        # informational only for TEXT fields

    # Set by ModelMeta during class creation
    name: str = field(default="", init=False)
    owner: type | None = field(default=None, init=False)

    def __set_name__(self, owner: type, name: str) -> None:
        self.name = name
        self.owner = owner

    def polars_dtype(self) -> pl.DataType:
        if self.dtype is None:
            raise ValueError(f"Field {self.name!r} has no dtype resolved")
        return POLARS_DTYPE_MAP[self.dtype]

    def sql_type(self) -> str:
        if self.dtype is None:
            raise ValueError(f"Field {self.name!r} has no dtype resolved")
        return SQL_TYPE_MAP[self.dtype]

    def copy(self) -> "Field":
        """Return a shallow copy (used by ModelMeta when inheriting fields)."""
        import copy
        return copy.copy(self)


@dataclass
class AutoField(Field):
    """Auto-incrementing integer primary key (SERIAL / GENERATED ALWAYS AS IDENTITY)."""
    dtype: FieldType = FieldType.INT
    nullable: bool = False
    primary_key: bool = True

    def sql_type(self) -> str:
        return "BIGSERIAL"


@dataclass
class ForeignKeyField(Field):
    """A column referencing another model's primary key."""
    dtype: FieldType = FieldType.BIGINT
    nullable: bool = False
    to: type | None = field(default=None)
    on_delete: str = "CASCADE"   # CASCADE | SET NULL | RESTRICT
    related_name: str = ""       # override for reverse accessor name

    def __init__(
        self,
        to: type,
        on_delete: str = "CASCADE",
        related_name: str = "",
        nullable: bool = False,
        **kwargs: Any,
    ) -> None:
        super().__init__(dtype=FieldType.BIGINT, nullable=nullable, **kwargs)
        self.to = to
        self.on_delete = on_delete
        self.related_name = related_name

    def sql_type(self) -> str:
        return "BIGINT"


_STR_TYPE_MAP: dict[str, FieldType] = {
    "int": FieldType.INT,
    "float": FieldType.FLOAT,
    "str": FieldType.TEXT,
    "bool": FieldType.BOOL,
    "bytes": FieldType.BYTES,
    "datetime": FieldType.DATETIME,
    "date": FieldType.DATE,
}


def field_from_annotation(py_type: type, metadata: Field | None) -> Field:
    """
    Given a Python annotation type (e.g. int, str) and optional Field metadata,
    return a fully-resolved Field instance.
    """
    # Import here to avoid circular imports
    try:
        import datetime
        extra_map = {
            datetime.datetime: FieldType.DATETIME,
            datetime.date: FieldType.DATE,
        }
        full_map = {**PY_TYPE_MAP, **extra_map}
    except ImportError:
        full_map = dict(PY_TYPE_MAP)

    if metadata is not None:
        f = metadata.copy()
    else:
        f = Field()

    if f.dtype is None:
        resolved = full_map.get(py_type)
        # Handle string annotations (from __future__ import annotations or failed get_type_hints)
        if resolved is None and isinstance(py_type, str):
            resolved = _STR_TYPE_MAP.get(py_type)
        if resolved is None:
            raise TypeError(
                f"Cannot infer FieldType from Python type {py_type!r}. "
                "Use Annotated[type, Field(dtype=FieldType.X)] to specify explicitly."
            )
        f.dtype = resolved

    return f
