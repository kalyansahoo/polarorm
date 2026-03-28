"""MigrationLoader — discover and topologically sort migration files."""
from __future__ import annotations

import importlib.util
import sys
from pathlib import Path
from typing import Any


class LoadedMigration:
    """A migration file loaded into memory."""

    def __init__(self, app_label: str, name: str, path: Path) -> None:
        self.app_label = app_label
        self.name = name
        self.path = path
        self._module: Any = None

    def load(self) -> None:
        spec = importlib.util.spec_from_file_location(
            f"polarorm_migration_{self.app_label}_{self.name}", self.path
        )
        mod = importlib.util.module_from_spec(spec)  # type: ignore[arg-type]
        spec.loader.exec_module(mod)  # type: ignore[union-attr]
        self._module = mod

    @property
    def migration_class(self):
        if self._module is None:
            self.load()
        return self._module.Migration

    @property
    def dependencies(self) -> list[tuple[str, str]]:
        return getattr(self.migration_class, "dependencies", [])

    @property
    def operations(self) -> list:
        return getattr(self.migration_class, "operations", [])

    @property
    def key(self) -> tuple[str, str]:
        return (self.app_label, self.name)

    def __repr__(self) -> str:
        return f"<Migration {self.app_label}.{self.name}>"


class MigrationLoader:
    """
    Discover migration files in one or more directories and return them
    in topological order (dependencies first).

    Directories are searched for files matching ``[0-9]*.py``.
    Each directory is associated with an *app_label* (the directory parent name
    by default).
    """

    def __init__(self) -> None:
        self._migrations: dict[tuple[str, str], LoadedMigration] = {}

    def load_from_directory(self, directory: str | Path, app_label: str | None = None) -> None:
        directory = Path(directory)
        if app_label is None:
            app_label = directory.parent.name

        for path in sorted(directory.glob("[0-9]*.py")):
            name = path.stem
            key = (app_label, name)
            if key not in self._migrations:
                m = LoadedMigration(app_label=app_label, name=name, path=path)
                self._migrations[key] = m

    def all_migrations(self) -> list[LoadedMigration]:
        """Return all loaded migrations in topological order."""
        return self._topological_sort()

    def _topological_sort(self) -> list[LoadedMigration]:
        """Kahn's algorithm for topological sorting."""
        in_degree: dict[tuple, int] = {k: 0 for k in self._migrations}
        dependents: dict[tuple, list[tuple]] = {k: [] for k in self._migrations}

        for key, m in self._migrations.items():
            for dep in m.dependencies:
                dep_key = tuple(dep)
                if dep_key in self._migrations:
                    in_degree[key] += 1
                    dependents[dep_key].append(key)

        queue = [k for k, d in in_degree.items() if d == 0]
        result: list[LoadedMigration] = []

        while queue:
            key = queue.pop(0)
            result.append(self._migrations[key])
            for child in dependents[key]:
                in_degree[child] -= 1
                if in_degree[child] == 0:
                    queue.append(child)

        if len(result) != len(self._migrations):
            raise ValueError("Circular dependency detected in migrations!")

        return result
