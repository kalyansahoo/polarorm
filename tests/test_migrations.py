"""Tests for migration system (no live DB required)."""
from __future__ import annotations

import tempfile
from pathlib import Path
from typing import Annotated

import pytest

from polarorm.fields import Field, ForeignKeyField
from polarorm.registry import registry
from polarorm.migration import ops as migration_ops
from polarorm.migration.state import MigrationState, _snapshot_model
from polarorm.migration.writer import MigrationWriter
from polarorm.migration.loader import MigrationLoader
from polarorm.sql.differ import SchemaDiffer
from polarorm.model import Model


# ------------------------------------------------------------------ #
# Fixtures
# ------------------------------------------------------------------ #

class User(Model):
    id: int
    name: Annotated[str, Field(nullable=False)]
    email: Annotated[str, Field(unique=True)]

    class Meta:
        table_name = "users"


class Post(Model):
    id: int
    title: Annotated[str, Field(nullable=False)]
    user_id: Annotated[int, ForeignKeyField(to=User)]

    class Meta:
        table_name = "posts"


# ------------------------------------------------------------------ #
# State tests
# ------------------------------------------------------------------ #

def test_snapshot_model():
    snap = _snapshot_model(User)
    assert snap.name == "users"
    assert "id" in snap.columns
    assert "name" in snap.columns
    assert "email" in snap.columns
    assert snap.columns["name"].nullable is False
    assert snap.columns["email"].unique is True


def test_migration_state_from_registry():
    # Re-register module-level models (registry is cleared before each test)
    registry.register(User)
    registry.register(Post)
    state = MigrationState.from_registry()
    assert "users" in state.tables
    assert "posts" in state.tables


# ------------------------------------------------------------------ #
# Ops SQL generation
# ------------------------------------------------------------------ #

def test_create_table_sql():
    op = migration_ops.CreateTable(
        table_name="articles",
        columns=[
            {"name": "id", "sql_type": "BIGSERIAL", "nullable": False, "primary_key": True},
            {"name": "title", "sql_type": "TEXT", "nullable": False},
        ],
    )
    sql = op.to_sql()
    assert "CREATE TABLE" in sql
    assert "articles" in sql
    assert "BIGSERIAL" in sql


def test_add_column_sql():
    op = migration_ops.AddColumn(
        table_name="users",
        column_name="bio",
        sql_type="TEXT",
        nullable=True,
    )
    sql = op.to_sql()
    assert "ALTER TABLE" in sql
    assert "ADD COLUMN" in sql
    assert "bio" in sql


def test_drop_column_sql():
    op = migration_ops.DropColumn(table_name="users", column_name="bio")
    sql = op.to_sql()
    assert "DROP COLUMN" in sql


def test_add_index_sql():
    op = migration_ops.AddIndex(table_name="users", columns=["email"], unique=True)
    sql = op.to_sql()
    assert "CREATE UNIQUE INDEX" in sql
    assert "users" in sql


def test_add_foreign_key_sql():
    op = migration_ops.AddForeignKey(
        table_name="posts",
        column_name="user_id",
        ref_table="users",
        ref_column="id",
    )
    sql = op.to_sql()
    assert "FOREIGN KEY" in sql
    assert "REFERENCES" in sql


# ------------------------------------------------------------------ #
# Differ tests
# ------------------------------------------------------------------ #

def test_differ_detects_new_table():
    registry.register(User)
    registry.register(Post)
    old = MigrationState()
    new = MigrationState.from_registry()
    ops_list = SchemaDiffer().diff(old, new)
    table_names = [op.table_name for op in ops_list if isinstance(op, migration_ops.CreateTable)]
    assert "users" in table_names
    assert "posts" in table_names


def test_differ_detects_dropped_table():
    registry.register(User)
    registry.register(Post)
    old = MigrationState.from_registry()
    new = MigrationState()
    ops_list = SchemaDiffer().diff(old, new)
    assert any(isinstance(op, migration_ops.DropTable) for op in ops_list)


def test_differ_detects_added_column():
    from polarorm.migration.state import TableSnapshot, ColumnSnapshot
    old = MigrationState(tables={
        "users": TableSnapshot(
            name="users",
            columns={
                "id": ColumnSnapshot("id", "BIGSERIAL", False, True, True),
                "name": ColumnSnapshot("name", "TEXT", False, False, False),
            }
        )
    })
    new = MigrationState(tables={
        "users": TableSnapshot(
            name="users",
            columns={
                "id": ColumnSnapshot("id", "BIGSERIAL", False, True, True),
                "name": ColumnSnapshot("name", "TEXT", False, False, False),
                "bio": ColumnSnapshot("bio", "TEXT", True, False, False),
            }
        )
    })
    ops_list = SchemaDiffer().diff(old, new)
    assert any(
        isinstance(op, migration_ops.AddColumn) and op.column_name == "bio"
        for op in ops_list
    )


def test_differ_no_changes():
    state = MigrationState.from_registry()
    ops_list = SchemaDiffer().diff(state, state.copy())
    assert ops_list == []


# ------------------------------------------------------------------ #
# Writer tests
# ------------------------------------------------------------------ #

def test_migration_writer_creates_file():
    ops_list = [
        migration_ops.CreateTable(
            table_name="users",
            columns=[{"name": "id", "sql_type": "BIGSERIAL", "nullable": False, "primary_key": True}],
        )
    ]
    with tempfile.TemporaryDirectory() as tmp:
        writer = MigrationWriter()
        path = writer.write(ops_list, app_label="blog", migrations_dir=tmp, name="initial")
        assert path.exists()
        content = path.read_text()
        assert "CreateTable" in content
        assert "class Migration" in content


def test_migration_writer_increments_number():
    ops_list = [migration_ops.DropTable(table_name="old")]
    with tempfile.TemporaryDirectory() as tmp:
        writer = MigrationWriter()
        p1 = writer.write(ops_list, app_label="blog", migrations_dir=tmp)
        p2 = writer.write(ops_list, app_label="blog", migrations_dir=tmp)
        assert p1.stem.startswith("0001")
        assert p2.stem.startswith("0002")


# ------------------------------------------------------------------ #
# Loader tests
# ------------------------------------------------------------------ #

def test_migration_loader_discovers_files():
    ops_list = [migration_ops.CreateTable(
        table_name="x",
        columns=[{"name": "id", "sql_type": "BIGSERIAL", "nullable": False, "primary_key": True}],
    )]
    with tempfile.TemporaryDirectory() as tmp:
        writer = MigrationWriter()
        writer.write(ops_list, app_label="blog", migrations_dir=tmp, name="initial")

        loader = MigrationLoader()
        loader.load_from_directory(tmp, app_label="blog")
        migs = loader.all_migrations()
        assert len(migs) == 1
        assert migs[0].name == "0001_initial"


def test_state_apply_create_table():
    state = MigrationState()
    op = migration_ops.CreateTable(
        table_name="widgets",
        columns=[{"name": "id", "sql_type": "BIGSERIAL", "nullable": False, "primary_key": True}],
    )
    op.apply_to_state(state)
    assert "widgets" in state.tables


def test_state_replay_history():
    ops_list = [
        migration_ops.CreateTable(
            table_name="items",
            columns=[{"name": "id", "sql_type": "BIGSERIAL", "nullable": False, "primary_key": True}],
        ),
        migration_ops.AddColumn(table_name="items", column_name="label", sql_type="TEXT"),
    ]
    state = MigrationState.from_migration_history(ops_list)
    assert "items" in state.tables
    assert "label" in state.tables["items"].columns
