"""FastAPI lifespan helper and Depends() utilities for polarorm."""
from __future__ import annotations

from contextlib import asynccontextmanager
from typing import AsyncGenerator

from fastapi import FastAPI, Request

from polarorm.connection.config import ConnectionConfig
from polarorm.query.executor import DBExecutor
from polarorm.query.planner import FrameCache


def polarorm_lifespan(config: ConnectionConfig, cache_ttl: float = 30.0):
    """
    Returns a FastAPI lifespan context manager that starts and stops
    the polarorm connection pool.

    Usage::

        config = ConnectionConfig(host="localhost", database="mydb", ...)

        app = FastAPI(lifespan=polarorm_lifespan(config))

    The executor is available via ``request.app.state.db_executor`` and
    the frame cache via ``request.app.state.frame_cache``.
    """
    @asynccontextmanager
    async def lifespan(app: FastAPI) -> AsyncGenerator[None, None]:
        executor = DBExecutor(config)
        await executor.connect()
        app.state.db_executor = executor
        app.state.frame_cache = FrameCache(ttl_seconds=cache_ttl)
        try:
            yield
        finally:
            await executor.disconnect()

    return lifespan


def get_db_executor(request: Request) -> DBExecutor:
    """Dependency that returns the DBExecutor from app state."""
    return request.app.state.db_executor


def get_frame_cache(request: Request) -> FrameCache:
    """Dependency that returns the FrameCache from app state."""
    return request.app.state.frame_cache
