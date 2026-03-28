"""Connection configuration."""
from __future__ import annotations

from dataclasses import dataclass, field


@dataclass
class ConnectionConfig:
    """
    Holds all parameters needed to connect to a PostgreSQL database.

    *dsn* takes priority over individual fields when building the URL.

    Example::

        config = ConnectionConfig(
            host="localhost",
            port=5432,
            database="mydb",
            user="postgres",
            password="secret",
        )
    """
    host: str = "localhost"
    port: int = 5432
    database: str = "postgres"
    user: str = "postgres"
    password: str = ""
    dsn: str = ""                   # full DSN overrides individual fields
    min_pool_size: int = 2
    max_pool_size: int = 10
    # Alias used by Model.Meta and executor lookup
    alias: str = "default"

    @property
    def asyncpg_dsn(self) -> str:
        """DSN string suitable for asyncpg.create_pool()."""
        if self.dsn:
            return self.dsn
        pwd = f":{self.password}" if self.password else ""
        return f"postgresql://{self.user}{pwd}@{self.host}:{self.port}/{self.database}"

    @property
    def connectorx_uri(self) -> str:
        """DSN string suitable for connectorx / polars.read_database_uri()."""
        return self.asyncpg_dsn.replace("postgresql://", "postgresql://", 1)

    @property
    def psycopg2_dsn(self) -> str:
        """DSN string suitable for psycopg2.connect() (sync DDL)."""
        if self.dsn:
            return self.dsn
        pwd = f" password={self.password}" if self.password else ""
        return (
            f"host={self.host} port={self.port} "
            f"dbname={self.database} user={self.user}{pwd}"
        )
