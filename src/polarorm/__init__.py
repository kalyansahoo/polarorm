"""
polarorm — A Polars-based ORM for FastAPI.

Quick start::

    from typing import Annotated
    from polarorm import Model, Field, ForeignKey, OneToMany

    class User(Model):
        id: int
        name: Annotated[str, Field(nullable=False)]
        email: Annotated[str, Field(unique=True)]
        posts: OneToMany["Post", "user_id"]

        class Meta:
            table_name = "users"

    # Query (async, returns Polars LazyFrame / DataFrame):
    df = await User.objects.filter(pl.col("name") == "Alice").collect()
"""

from polarorm.fields import AutoField, Field, ForeignKeyField, FieldType
from polarorm.model import Model
from polarorm.registry import registry
from polarorm.relations import OneToMany, ManyToMany

__all__ = [
    "Model",
    "Field",
    "AutoField",
    "ForeignKeyField",
    "FieldType",
    "OneToMany",
    "ManyToMany",
    "registry",
]

__version__ = "0.1.0"
