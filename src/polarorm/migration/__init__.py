from polarorm.migration import ops
from polarorm.migration.loader import MigrationLoader, LoadedMigration
from polarorm.migration.runner import MigrationRunner
from polarorm.migration.state import MigrationState
from polarorm.migration.writer import MigrationWriter


class Migration:
    """Base class for migration files."""
    dependencies: list = []
    operations: list = []


__all__ = [
    "ops",
    "Migration",
    "MigrationLoader",
    "LoadedMigration",
    "MigrationRunner",
    "MigrationState",
    "MigrationWriter",
]
