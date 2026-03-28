"""ManyToMany relation descriptor."""
from __future__ import annotations

from typing import TYPE_CHECKING, Generic, TypeVar

import polars as pl

from polarorm.relations.base import RelationDescriptor

if TYPE_CHECKING:
    from polarorm.model import Model
    from polarorm.query.builder import QueryBuilder

M = TypeVar("M", bound="Model")


class ManyToMany(RelationDescriptor, Generic[M]):
    """
    Declares a many-to-many relationship via a join/through table.

    Example::

        class Post(Model):
            id: int
            tags: ManyToMany["Tag"]

    This auto-generates a through table named ``post_tag`` with columns
    ``post_id`` and ``tag_id``.  You can override the through table::

        class Post(Model):
            id: int
            tags: ManyToMany["Tag", "post_tags"]

    Accessing ``post.tags`` returns a QueryBuilder that emits a JOIN query.
    """

    def __init__(
        self,
        to: type[M] | str,
        through: str | None = None,
        source_fk: str = "",
        target_fk: str = "",
    ) -> None:
        self._to = to
        self._through = through       # explicit through-table name
        self._source_fk = source_fk  # e.g. "post_id"
        self._target_fk = target_fk  # e.g. "tag_id"

    def __class_getitem__(cls, params) -> "ManyToMany":  # type: ignore[override]
        if isinstance(params, str) or (isinstance(params, type)):
            instance = cls.__new__(cls)
            instance._to = params
            instance._through = None
            instance._source_fk = ""
            instance._target_fk = ""
            return instance  # type: ignore[return-value]
        if isinstance(params, tuple):
            to = params[0]
            through = params[1] if len(params) > 1 else None
            instance = cls.__new__(cls)
            instance._to = to
            instance._through = through
            instance._source_fk = ""
            instance._target_fk = ""
            return instance  # type: ignore[return-value]
        raise TypeError("ManyToMany expects [ModelType] or [ModelType, 'through_table']")

    @property
    def related_model(self) -> type["Model"]:
        if isinstance(self._to, str):
            from polarorm.registry import registry
            model = registry.get(self._to)
            if model is None:
                raise LookupError(f"Model {self._to!r} not found in registry.")
            self._to = model
        return self._to  # type: ignore[return-value]

    def _through_table(self) -> str:
        if self._through:
            return self._through
        # Auto-generate: alphabetical order to be deterministic
        names = sorted([self.owner._meta.table_name, self.related_model._meta.table_name])
        return "_".join(names)

    def _source_fk_col(self) -> str:
        return self._source_fk or f"{self.owner._meta.table_name}_id"

    def _target_fk_col(self) -> str:
        return self._target_fk or f"{self.related_model._meta.table_name}_id"

    def _build_query(self, obj: "Model") -> "QueryBuilder":
        from polarorm.query.builder import QueryBuilder, JoinSpec
        pk_val = getattr(obj, obj._meta.pk_field.name)
        target = self.related_model
        through = self._through_table()
        src_fk = self._source_fk_col()
        tgt_fk = self._target_fk_col()
        target_pk = target._meta.pk_field.name

        join = JoinSpec(
            table=through,
            left_col=f"{target._meta.table_name}.{target_pk}",
            right_col=f"{through}.{tgt_fk}",
            kind="INNER",
        )
        return (
            QueryBuilder(model=target)
            .add_join(join)
            .filter(pl.col(f"{through}.{src_fk}") == pk_val)
        )

    def through_table_ddl(self) -> dict:
        """Return a description of the auto-generated through table for schema compiler."""
        return {
            "table_name": self._through_table(),
            "source_model": self.owner,
            "target_model": self.related_model,
            "source_fk": self._source_fk_col(),
            "target_fk": self._target_fk_col(),
        }
