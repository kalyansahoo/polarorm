"""polarorm CLI — make_migration and migrate commands."""
from __future__ import annotations

import asyncio
import importlib
import sys
from pathlib import Path
from typing import Annotated, Optional

import typer
from rich.console import Console
from rich.table import Table

app = typer.Typer(
    name="polarorm",
    help="polarorm — Polars ORM for FastAPI",
    no_args_is_help=True,
)
console = Console()


def _load_models(models_module: str) -> None:
    """Import the models module so its classes register in ModelRegistry."""
    try:
        importlib.import_module(models_module)
    except ImportError as e:
        console.print(f"[red]Error:[/red] Could not import {models_module!r}: {e}")
        raise typer.Exit(1)


@app.command("make_migration")
def make_migration(
    app_label: Annotated[str, typer.Argument(help="App label (used in dependency tracking)")],
    migrations_dir: Annotated[
        str,
        typer.Option("--migrations-dir", "-d", help="Path to migrations directory"),
    ] = "migrations",
    models_module: Annotated[
        str,
        typer.Option("--models", "-m", help="Python module path containing models"),
    ] = "models",
    name: Annotated[
        str,
        typer.Option("--name", "-n", help="Migration name (slug)"),
    ] = "",
    empty: Annotated[
        bool,
        typer.Option("--empty", help="Create an empty migration"),
    ] = False,
) -> None:
    """
    Detect schema changes and write a new migration file.

    Example:
        polarorm make_migration blog --models blog.models --migrations-dir blog/migrations
    """
    _load_models(models_module)

    from polarorm.migration.state import MigrationState
    from polarorm.migration.loader import MigrationLoader
    from polarorm.migration.writer import MigrationWriter
    from polarorm.sql.differ import SchemaDiffer

    mig_path = Path(migrations_dir)

    # Build current state from models
    new_state = MigrationState.from_registry()

    if empty:
        operations = []
    else:
        # Replay existing migrations to get old state
        loader = MigrationLoader()
        if mig_path.exists():
            loader.load_from_directory(mig_path, app_label=app_label)

        all_migs = loader.all_migrations()
        all_ops = [op for m in all_migs for op in m.operations]
        old_state = MigrationState.from_migration_history(all_ops)

        operations = SchemaDiffer().diff(old_state, new_state)

    if not operations and not empty:
        console.print("[green]No changes detected.[/green]")
        raise typer.Exit(0)

    writer = MigrationWriter()

    # Compute dependencies
    deps: list[tuple[str, str]] = []
    if mig_path.exists():
        existing = sorted(mig_path.glob("[0-9]*.py"))
        if existing:
            last_name = existing[-1].stem
            deps = [(app_label, last_name)]

    outpath = writer.write(
        operations=operations,
        app_label=app_label,
        migrations_dir=mig_path,
        name=name,
        dependencies=deps,
    )

    console.print(f"[green]Created migration:[/green] {outpath}")
    for op in operations:
        console.print(f"  • {op.describe()}")


@app.command("migrate")
def migrate(
    app_label: Annotated[
        Optional[str],
        typer.Argument(help="App label to migrate (default: all)"),
    ] = None,
    migrations_dir: Annotated[
        str,
        typer.Option("--migrations-dir", "-d", help="Path to migrations directory"),
    ] = "migrations",
    models_module: Annotated[
        str,
        typer.Option("--models", "-m", help="Python module path containing models"),
    ] = "models",
    database_url: Annotated[
        str,
        typer.Option("--db", envvar="DATABASE_URL", help="PostgreSQL connection URL"),
    ] = "",
    plan: Annotated[
        bool,
        typer.Option("--plan", help="Print SQL without applying"),
    ] = False,
    fake: Annotated[
        bool,
        typer.Option("--fake", help="Mark migrations as applied without running SQL"),
    ] = False,
    target: Annotated[
        Optional[str],
        typer.Option("--target", help="Apply migrations up to this name (e.g. 0002)"),
    ] = None,
) -> None:
    """
    Apply pending migrations to the database.

    Example:
        polarorm migrate --db postgresql://user:pass@localhost/mydb
    """
    if not database_url:
        console.print("[red]Error:[/red] --db / DATABASE_URL is required.")
        raise typer.Exit(1)

    _load_models(models_module)

    from polarorm.migration.loader import MigrationLoader
    from polarorm.migration.runner import MigrationRunner
    from polarorm.connection.config import ConnectionConfig
    from polarorm.connection.pool import AsyncPool

    mig_path = Path(migrations_dir)
    if not mig_path.exists():
        console.print(f"[yellow]No migrations directory found at {mig_path}[/yellow]")
        raise typer.Exit(0)

    loader = MigrationLoader()
    loader.load_from_directory(mig_path, app_label=app_label or mig_path.parent.name)
    all_migs = loader.all_migrations()

    if target:
        # Truncate to target
        all_migs = [m for m in all_migs if m.name <= target]

    async def _run() -> None:
        config = ConnectionConfig(dsn=database_url)
        pool = AsyncPool(config)
        await pool.connect()
        try:
            runner = MigrationRunner(pool)
            pending = await runner.pending_migrations(all_migs)

            if not pending:
                console.print("[green]Already up to date.[/green]")
                return

            if plan:
                sql = runner.plan_sql(pending)
                console.print(sql)
                return

            for m in pending:
                console.print(f"Applying [cyan]{m.app_label}.{m.name}[/cyan]...", end=" ")
                await runner.apply(m, fake=fake)
                console.print("[green]OK[/green]")
        finally:
            await pool.disconnect()

    asyncio.run(_run())
