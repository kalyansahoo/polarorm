"""Blog FastAPI application demonstrating polarorm."""
from __future__ import annotations

import os
from typing import Annotated, Any

import polars as pl
from fastapi import Depends, FastAPI, HTTPException, Query
from pydantic import BaseModel as PydanticModel

from polarorm.connection.config import ConnectionConfig
from polarorm.fastapi.dependencies import get_db_executor, polarorm_lifespan
from polarorm.fastapi.pagination import Page, paginate

# Import models to register them in the global registry
from examples.blog.models import Comment, Post, Tag, User

# ------------------------------------------------------------------ #
# App setup
# ------------------------------------------------------------------ #

DATABASE_URL = os.environ.get("DATABASE_URL", "postgresql://postgres@localhost/blog")

config = ConnectionConfig(dsn=DATABASE_URL)
app = FastAPI(title="Blog API", lifespan=polarorm_lifespan(config))


# ------------------------------------------------------------------ #
# Pydantic schemas
# ------------------------------------------------------------------ #

class UserIn(PydanticModel):
    name: str
    email: str


class PostIn(PydanticModel):
    title: str
    body: str | None = None
    user_id: int


class CommentIn(PydanticModel):
    body: str
    post_id: int
    user_id: int


# ------------------------------------------------------------------ #
# Routes
# ------------------------------------------------------------------ #

@app.get("/users", response_model=Page)
async def list_users(page: int = Query(1, ge=1), page_size: int = Query(20, ge=1, le=100)):
    """List all users with pagination."""
    return await paginate(User.objects.order_by(pl.col("id")), page=page, page_size=page_size)


@app.get("/users/{user_id}")
async def get_user(user_id: int) -> dict[str, Any]:
    try:
        user = await User.get(id=user_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="User not found")
    return {"id": user_id, "name": getattr(user, "name", None), "email": getattr(user, "email", None)}


@app.post("/users", status_code=201)
async def create_user(data: UserIn) -> dict[str, Any]:
    user = User(name=data.name, email=data.email)
    await user.save()
    return {"id": getattr(user, "id", None), "name": data.name, "email": data.email}


@app.get("/users/{user_id}/posts")
async def list_user_posts(user_id: int, page: int = Query(1, ge=1)) -> Page:
    """List all posts by a user — uses OneToMany relation (lazy)."""
    try:
        user = await User.get(id=user_id)
    except LookupError:
        raise HTTPException(status_code=404, detail="User not found")
    return await paginate(user.posts, page=page)


@app.get("/posts", response_model=Page)
async def list_posts(
    page: int = Query(1, ge=1),
    title_contains: str | None = Query(None),
) -> Page:
    qb = Post.objects.order_by(pl.col("id"))
    if title_contains:
        qb = qb.filter(pl.col("title").str.contains(title_contains))
    return await paginate(qb, page=page)


@app.post("/posts", status_code=201)
async def create_post(data: PostIn) -> dict[str, Any]:
    post = Post(title=data.title, body=data.body, user_id=data.user_id)
    await post.save()
    return {"id": getattr(post, "id", None), "title": data.title}


@app.post("/comments", status_code=201)
async def create_comment(data: CommentIn) -> dict[str, Any]:
    comment = Comment(body=data.body, post_id=data.post_id, user_id=data.user_id)
    await comment.save()
    return {"id": getattr(comment, "id", None)}


@app.get("/health")
async def health() -> dict[str, str]:
    return {"status": "ok"}
