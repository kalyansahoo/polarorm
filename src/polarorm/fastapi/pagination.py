"""LazyFrame-aware paginator for FastAPI routes."""
from __future__ import annotations

from dataclasses import dataclass
from typing import Any, Generic, TypeVar

from polarorm.query.builder import QueryBuilder

T = TypeVar("T")


@dataclass
class Page(Generic[T]):
    items: list[T]
    total: int
    page: int
    page_size: int

    @property
    def pages(self) -> int:
        if self.page_size == 0:
            return 0
        return (self.total + self.page_size - 1) // self.page_size

    @property
    def has_next(self) -> bool:
        return self.page < self.pages

    @property
    def has_prev(self) -> bool:
        return self.page > 1


async def paginate(
    qb: QueryBuilder,
    page: int = 1,
    page_size: int = 20,
) -> Page[dict[str, Any]]:
    """
    Execute a QueryBuilder with pagination and return a Page.

    Example::

        @app.get("/users")
        async def list_users(page: int = 1):
            return await paginate(User.objects.order_by(pl.col("id")), page=page)
    """
    if page < 1:
        page = 1
    if page_size < 1:
        page_size = 1

    total = await qb.count()
    df = await qb.offset((page - 1) * page_size).limit(page_size).collect()
    items = df.to_dicts()

    return Page(items=items, total=total, page=page, page_size=page_size)
