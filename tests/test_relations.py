"""Tests for relation descriptors (no live DB)."""
from __future__ import annotations

from typing import Annotated

import polars as pl
import pytest

from polarorm.fields import Field, ForeignKeyField
from polarorm.model import Model
from polarorm.query.builder import QueryBuilder
from polarorm.registry import registry
from polarorm.relations import OneToMany, ManyToMany


class Author(Model):
    id: int
    name: str

    class Meta:
        table_name = "authors"


class Article(Model):
    id: int
    title: Annotated[str, Field(nullable=False)]
    author_id: Annotated[int, ForeignKeyField(to=Author)]
    tags: ManyToMany["ArticleTag"]

    class Meta:
        table_name = "articles"


class ArticleTag(Model):
    id: int
    name: Annotated[str, Field(unique=True)]

    class Meta:
        table_name = "article_tags"


# Wire relation manually (normally done in model body)
Author.articles = OneToMany(to=Article, fk_field="author_id")
Author.articles.__set_name__(Author, "articles")


def _register_all():
    for m in [Author, Article, ArticleTag]:
        try:
            registry.register(m)
        except ValueError:
            pass


def test_one_to_many_descriptor_on_class():
    """Accessing on the class returns the descriptor itself."""
    _register_all()
    assert isinstance(Author.__dict__.get("articles") or Author.articles, OneToMany)


def test_one_to_many_builds_querybuilder():
    _register_all()
    author = Author(id=42, name="Ada")
    qb = Author.articles._build_query(author)
    assert isinstance(qb, QueryBuilder)
    assert qb._model is Article
    # Should have a filter for author_id == 42
    assert len(qb._filters) == 1


def test_one_to_many_forward_ref():
    """OneToMany should resolve string refs via registry."""
    _register_all()
    from polarorm.relations.one_to_many import OneToMany as OTM
    rel = OTM(to="Article", fk_field="author_id")
    rel.__set_name__(Author, "articles2")
    assert rel.related_model is Article


def test_many_to_many_through_table_name():
    _register_all()
    rel = ManyToMany(to=ArticleTag)
    rel.__set_name__(Article, "tags")
    through = rel._through_table()
    assert "article" in through.lower()


def test_many_to_many_builds_querybuilder_with_join():
    _register_all()
    m2m = ManyToMany(to=ArticleTag)
    m2m.__set_name__(Article, "tags")
    article = Article(id=7, title="Test", author_id=1)
    qb = m2m._build_query(article)
    assert isinstance(qb, QueryBuilder)
    assert len(qb._joins) == 1
    assert len(qb._filters) == 1
