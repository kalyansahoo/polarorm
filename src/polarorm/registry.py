"""Global model registry."""
from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from polarorm.model import Model


class ModelRegistry:
    """Singleton that tracks all registered Model subclasses."""

    _instance: "ModelRegistry | None" = None
    _models: dict[str, type["Model"]]

    def __new__(cls) -> "ModelRegistry":
        if cls._instance is None:
            obj = super().__new__(cls)
            obj._models = {}
            cls._instance = obj
        return cls._instance

    def register(self, model: type["Model"]) -> None:
        key = model.__name__
        if key in self._models and self._models[key] is not model:
            raise ValueError(f"A model named {key!r} is already registered.")
        self._models[key] = model

    def get(self, name: str) -> type["Model"] | None:
        return self._models.get(name)

    def all(self) -> list[type["Model"]]:
        return list(self._models.values())

    def clear(self) -> None:
        """Clear all registered models (useful for testing)."""
        self._models.clear()


registry = ModelRegistry()
