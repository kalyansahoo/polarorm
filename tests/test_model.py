"""Tests for Model metaclass and ModelOptions."""
from __future__ import annotations

from typing import Annotated

import pytest

from polarorm.fields import AutoField, Field, ForeignKeyField, FieldType
from polarorm.model import Model
from polarorm.registry import registry


# Module-level models used by FK tests (function-local classes can't resolve
# each other via string annotations when from __future__ import annotations is active)
class _AuthorForFK(Model):
    id: int
    name: Annotated[str, Field(nullable=False)]

    class Meta:
        table_name = "authors_for_fk"


class _BookForFK(Model):
    id: int
    author_id: Annotated[int, ForeignKeyField(to=_AuthorForFK, on_delete="CASCADE")]

    class Meta:
        table_name = "books_for_fk"


def test_model_registers_in_registry():
    class Article(Model):
        id: int
        title: Annotated[str, Field(nullable=False)]

    assert registry.get("Article") is Article


def test_model_default_table_name():
    class BlogPost(Model):
        id: int

    assert BlogPost._meta.table_name == "blog_post"


def test_model_explicit_table_name():
    class Foo(Model):
        id: int

        class Meta:
            table_name = "custom_table"

    assert Foo._meta.table_name == "custom_table"


def test_model_pk_auto_detected():
    class Item(Model):
        id: int
        name: str

    assert Item._meta.pk_field.name == "id"
    assert isinstance(Item._meta.pk_field, AutoField)


def test_model_fields_collected():
    class Widget(Model):
        id: int
        color: str
        weight: float

    assert "color" in Widget._meta.fields
    assert "weight" in Widget._meta.fields
    assert Widget._meta.fields["color"].dtype == FieldType.TEXT
    assert Widget._meta.fields["weight"].dtype == FieldType.FLOAT


def test_model_fk_field_collected():
    # Use module-level models to avoid string annotation resolution issues
    # (from __future__ import annotations makes function-local classes unresolvable)
    registry.register(_AuthorForFK)
    registry.register(_BookForFK)
    assert "author_id" in _BookForFK._meta.fk_fields
    fk = _BookForFK._meta.fk_fields["author_id"]
    assert fk.to is _AuthorForFK


def test_model_no_pk_raises():
    with pytest.raises(TypeError, match="no primary key"):
        class NoPK(Model):
            name: str


def test_model_repr():
    class Cat(Model):
        id: int
        name: str

    cat = Cat(id=1, name="Mittens")
    assert "Cat" in repr(cat)
    assert "pk=1" in repr(cat)


def test_model_objects_returns_querybuilder():
    class Dog(Model):
        id: int

    from polarorm.query.builder import QueryBuilder
    qb = Dog.objects()
    assert isinstance(qb, QueryBuilder)
    assert qb._model is Dog


def test_model_annotated_field_nullable():
    # Use Field(nullable=True) explicitly instead of Optional[str] to avoid
    # string annotation resolution issues for function-local classes.
    class PostLocal(Model):
        id: int
        body: Annotated[str, Field(nullable=True)]

        class Meta:
            table_name = "posts_local"

    assert PostLocal._meta.fields["body"].nullable is True
