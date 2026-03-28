"""OneToMany relation descriptor."""
from __future__ import annotations

from typing import TYPE_CHECKING, Generic, TypeVar

import polars as pl

from polarorm.relations.base import RelationDescriptor

if TYPE_CHECKING:
    from polarorm.model import Model
    from polarorm.query.builder import QueryBuilder

M = TypeVar("M", bound="Model")


class OneToMany(RelationDescriptor, Generic[M]):
    """
    Declares the "many" side of a one-to-many relationship.

    Example::

        class User(Model):
            id: int
            posts: OneToMany["Post", "user_id"]

    Accessing ``user.posts`` returns a QueryBuilder pre-filtered by
    ``post.user_id == user.id``.  No query fires until ``.collect()``
    or another terminal is awaited.
    """

    def __init__(self, to: type[M] | str, fk_field: str) -> None:
        self._to = to            # Model class or forward-ref string
        self._fk_field = fk_field

    # Support class-body syntax: OneToMany["Post", "user_id"]
    def __class_getitem__(cls, params: tuple) -> "OneToMany":  # type: ignore[override]
        if isinstance(params, tuple) and len(params) == 2:
            to, fk_field = params
            instance = cls.__new__(cls)
            instance._to = to
            instance._fk_field = fk_field
            return instance  # type: ignore[return-value]
        raise TypeError("OneToMany expects exactly two type params: [ModelType, 'fk_field']")

    @property
    def related_model(self) -> type["Model"]:
        if isinstance(self._to, str):
            from polarorm.registry import registry
            model = registry.get(self._to)
            if model is None:
                raise LookupError(f"Model {self._to!r} not found in registry.")
            self._to = model
        return self._to  # type: ignore[return-value]

    def _build_query(self, obj: "Model") -> "QueryBuilder":
        from polarorm.query.builder import QueryBuilder
        pk_val = getattr(obj, obj._meta.pk_field.name)
        return QueryBuilder(model=self.related_model).filter(
            pl.col(self._fk_field) == pk_val
        )
