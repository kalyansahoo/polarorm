"""Blog example models."""
from __future__ import annotations

from typing import Annotated

from polarorm import Model, Field, ForeignKeyField, OneToMany
from polarorm.relations import ManyToMany


class User(Model):
    id: int
    name: Annotated[str, Field(nullable=False)]
    email: Annotated[str, Field(unique=True, nullable=False)]
    posts: OneToMany["Post", "user_id"]

    class Meta:
        table_name = "users"


class Tag(Model):
    id: int
    name: Annotated[str, Field(unique=True, nullable=False)]

    class Meta:
        table_name = "tags"


class Post(Model):
    id: int
    title: Annotated[str, Field(nullable=False)]
    body: Annotated[str, Field(nullable=True)]
    user_id: Annotated[int, ForeignKeyField(to=User, on_delete="CASCADE")]
    tags: ManyToMany["Tag"]

    class Meta:
        table_name = "posts"


class Comment(Model):
    id: int
    body: Annotated[str, Field(nullable=False)]
    post_id: Annotated[int, ForeignKeyField(to=Post, on_delete="CASCADE")]
    user_id: Annotated[int, ForeignKeyField(to=User, on_delete="CASCADE")]

    class Meta:
        table_name = "comments"
