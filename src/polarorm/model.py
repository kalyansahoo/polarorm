"""Base Model class and ModelMeta metaclass."""
from __future__ import annotations

import typing
from dataclasses import dataclass
from typing import Any, ClassVar, get_args, get_origin, get_type_hints

from polarorm.fields import (
    AutoField,
    Field,
    ForeignKeyField,
    FieldType,
    field_from_annotation,
)
from polarorm.registry import registry


@dataclass
class ModelOptions:
    """Computed metadata for a Model class, stored in Model._meta."""
    table_name: str
    pk_field: Field
    fields: dict[str, Field]          # column_name → Field (excludes relations)
    fk_fields: dict[str, ForeignKeyField]  # column_name → ForeignKeyField
    db_alias: str = "default"

    @property
    def all_fields(self) -> dict[str, Field]:
        return {**self.fields, **self.fk_fields}


class ModelMeta(type):
    """
    Metaclass for Model.

    On class creation it:
    1. Reads __annotations__ and extracts Field metadata from Annotated types.
    2. Infers a FieldType from the Python annotation when no explicit dtype given.
    3. Detects the primary key (field named 'id' with int type, or field with
       primary_key=True).
    4. Builds ModelOptions and attaches it as cls._meta.
    5. Registers the class in the global ModelRegistry.
    """

    def __new__(
        mcs,
        name: str,
        bases: tuple[type, ...],
        namespace: dict[str, Any],
    ) -> type:
        cls = super().__new__(mcs, name, bases, namespace)

        # Skip the abstract Model base itself
        if name == "Model" and not any(isinstance(b, ModelMeta) for b in bases):
            return cls

        # Determine table name: Meta.table_name or snake_case of class name
        meta_inner = namespace.get("Meta")
        table_name: str = (
            getattr(meta_inner, "table_name", None)
            or _to_snake(name)
        )
        db_alias: str = getattr(meta_inner, "db_alias", "default")

        # Gather annotations — use get_type_hints() to resolve string annotations
        # (from __future__ import annotations turns all annotations to strings)
        import sys
        # Collect hints from each base in MRO order, excluding Model itself
        raw_annotations: dict[str, Any] = {}
        for base in reversed(cls.__mro__):
            if base is object or base.__name__ == "Model":
                continue
            try:
                hints = typing.get_type_hints(base, include_extras=True)
                raw_annotations.update(hints)
            except Exception:
                # Fallback: raw string annotations (e.g. class defined inside a function).
                # Try to eval each annotation string in the module's namespace.
                module = sys.modules.get(base.__module__)
                mod_ns: dict = getattr(module, "__dict__", {}) if module else {}
                for ann_name, ann_val in vars(base).get("__annotations__", {}).items():
                    if isinstance(ann_val, str):
                        try:
                            raw_annotations[ann_name] = eval(ann_val, mod_ns)  # noqa: S307
                        except Exception:
                            raw_annotations[ann_name] = ann_val  # keep as string
                    else:
                        raw_annotations[ann_name] = ann_val

        fields: dict[str, Field] = {}
        fk_fields: dict[str, ForeignKeyField] = {}
        pk_field: Field | None = None

        for attr_name, annotation in raw_annotations.items():
            # Skip ClassVar, private, and non-field annotations
            if attr_name.startswith("_"):
                continue
            if get_origin(annotation) is ClassVar:
                continue
            # Skip relation descriptors (they are not DB columns)
            from polarorm.relations.base import RelationDescriptor
            # The annotation itself may be a RelationDescriptor instance when
            # get_type_hints() resolves ManyToMany["X"] or OneToMany["X", "fk"]
            if isinstance(annotation, RelationDescriptor):
                annotation.__set_name__(cls, attr_name)
                setattr(cls, attr_name, annotation)
                continue
            existing_value = namespace.get(attr_name) or getattr(cls, attr_name, None)
            if isinstance(existing_value, RelationDescriptor):
                continue

            # Unwrap Annotated[T, Field(...)] or plain T
            field_meta: Field | None = None
            py_type = annotation

            if get_origin(annotation) is typing.Annotated:
                args = get_args(annotation)
                py_type = args[0]
                for arg in args[1:]:
                    if isinstance(arg, Field):
                        field_meta = arg
                        break

            # Handle Optional[T] → T (nullable)
            origin = get_origin(py_type)
            if origin is typing.Union:
                union_args = [a for a in get_args(py_type) if a is not type(None)]
                if len(union_args) == 1:
                    py_type = union_args[0]
                    if field_meta is None:
                        field_meta = Field(nullable=True)
                    else:
                        field_meta = field_meta.copy()
                        field_meta.nullable = True

            # ForeignKeyField is already a Field instance with full metadata
            if isinstance(field_meta, ForeignKeyField):
                field_meta = field_meta.copy()
                field_meta.name = attr_name
                field_meta.owner = cls
                fk_fields[attr_name] = field_meta
                # Set descriptor on class
                setattr(cls, attr_name, field_meta)
                continue

            # Auto-detect primary key: field named 'id' of type int with no other PK
            if attr_name == "id" and py_type in (int, "int") and field_meta is None:
                f = AutoField()
            else:
                f = field_from_annotation(py_type, field_meta)

            f.name = attr_name
            f.owner = cls

            if f.primary_key:
                pk_field = f

            fields[attr_name] = f
            setattr(cls, attr_name, f)

        if pk_field is None:
            # Fallback: look in inherited models
            for f in fields.values():
                if f.primary_key:
                    pk_field = f
                    break

        if pk_field is None and fields:
            raise TypeError(
                f"Model {name!r} has no primary key. "
                "Add an `id: int` field or mark a field with Field(primary_key=True)."
            )

        if pk_field is not None:
            cls._meta = ModelOptions(
                table_name=table_name,
                pk_field=pk_field,
                fields=fields,
                fk_fields=fk_fields,
                db_alias=db_alias,
            )
            registry.register(cls)

        return cls


class Model(metaclass=ModelMeta):
    """
    Base class for all polarorm models.

    Example::

        class Post(Model):
            id: int
            title: Annotated[str, Field(nullable=False)]
            user_id: Annotated[int, ForeignKey(User, on_delete="CASCADE")]

            class Meta:
                table_name = "posts"
    """

    _meta: ClassVar[ModelOptions]

    def __init__(self, **kwargs: Any) -> None:
        for key, value in kwargs.items():
            setattr(self, key, value)

    def __repr__(self) -> str:
        pk_val = getattr(self, self._meta.pk_field.name, None)
        return f"<{self.__class__.__name__} pk={pk_val}>"

    # ------------------------------------------------------------------ #
    # Query interface — returns QueryBuilder (lazy, no DB hit yet)
    # ------------------------------------------------------------------ #

    @classmethod
    def objects(cls) -> "QueryBuilder":
        from polarorm.query.builder import QueryBuilder
        return QueryBuilder(model=cls)

    @classmethod
    async def get(cls, **kwargs: Any) -> "Model":
        import polars as pl
        exprs = [pl.col(k) == v for k, v in kwargs.items()]
        qb = cls.objects()
        for expr in exprs:
            qb = qb.filter(expr)
        results = await qb.collect()
        if len(results) == 0:
            raise LookupError(f"{cls.__name__} matching {kwargs} not found.")
        if len(results) > 1:
            raise LookupError(f"Multiple {cls.__name__} objects returned for {kwargs}.")
        return cls(**results.row(0, named=True))

    # ------------------------------------------------------------------ #
    # Persistence
    # ------------------------------------------------------------------ #

    async def save(self) -> None:
        from polarorm.query.executor import get_executor
        executor = get_executor(self._meta.db_alias)
        pk_name = self._meta.pk_field.name
        pk_val = getattr(self, pk_name, None)
        data = {
            f: getattr(self, f, None)
            for f in self._meta.all_fields
            if f != pk_name or pk_val is not None
        }
        if pk_val is None:
            new_pk = await executor.insert(self._meta.table_name, data, return_field=pk_name)
            setattr(self, pk_name, new_pk)
        else:
            await executor.update(
                self._meta.table_name,
                data,
                where={pk_name: pk_val},
            )
        # Invalidate cache
        from polarorm.query.planner import get_cache
        get_cache().invalidate(self.__class__.__name__)

    async def delete(self) -> None:
        from polarorm.query.executor import get_executor
        executor = get_executor(self._meta.db_alias)
        pk_name = self._meta.pk_field.name
        pk_val = getattr(self, pk_name)
        await executor.delete(self._meta.table_name, where={pk_name: pk_val})
        from polarorm.query.planner import get_cache
        get_cache().invalidate(self.__class__.__name__)

    @classmethod
    async def bulk_create(cls, rows: list[dict[str, Any]]) -> None:
        from polarorm.query.executor import get_executor
        executor = get_executor(cls._meta.db_alias)
        await executor.bulk_insert(cls._meta.table_name, rows)
        from polarorm.query.planner import get_cache
        get_cache().invalidate(cls.__name__)


# Forward reference resolution helper
# Import QueryBuilder lazily to avoid circular import
def _to_snake(name: str) -> str:
    """Convert CamelCase class name to snake_case table name."""
    import re
    s1 = re.sub(r"(.)([A-Z][a-z]+)", r"\1_\2", name)
    return re.sub(r"([a-z0-9])([A-Z])", r"\1_\2", s1).lower()
