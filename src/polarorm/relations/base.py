"""Abstract base for relation descriptors."""
from __future__ import annotations

from abc import ABC, abstractmethod
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from polarorm.model import Model
    from polarorm.query.builder import QueryBuilder


class RelationDescriptor(ABC):
    """
    Descriptor attached to a Model class to represent a relationship.
    Accessing the attribute on a model *instance* returns a QueryBuilder
    pre-filtered to that instance's related objects (lazy — no DB hit yet).
    Accessing on the class returns the descriptor itself.
    """

    attr_name: str
    owner: type["Model"]

    def __set_name__(self, owner: type, name: str) -> None:
        self.attr_name = name
        self.owner = owner  # type: ignore[assignment]

    def __get__(self, obj: "Model | None", objtype: type | None = None) -> "QueryBuilder | RelationDescriptor":
        if obj is None:
            return self  # type: ignore[return-value]
        return self._build_query(obj)

    @abstractmethod
    def _build_query(self, obj: "Model") -> "QueryBuilder":
        """Return a QueryBuilder scoped to the given model instance."""
