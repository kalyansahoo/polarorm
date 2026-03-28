"""connectorx-based bulk reader that returns Polars LazyFrames."""
from __future__ import annotations

import polars as pl

from polarorm.connection.config import ConnectionConfig


class BulkReader:
    """
    Uses connectorx (via polars.read_database_uri) to execute a SELECT query
    and return the result as a Polars LazyFrame.

    For large tables, connectorx supports parallel partitioned reads when
    *partition_on* and *partition_num* are supplied.
    """

    def __init__(self, config: ConnectionConfig) -> None:
        self._uri = config.connectorx_uri

    def read(
        self,
        sql: str,
        partition_on: str | None = None,
        partition_num: int = 4,
    ) -> pl.LazyFrame:
        """
        Execute *sql* and return results as a LazyFrame.

        If *partition_on* is given (must be an integer column), connectorx
        executes the query in parallel across *partition_num* chunks — useful
        for large tables.
        """
        if partition_on:
            df = pl.read_database_uri(
                sql,
                uri=self._uri,
                engine="connectorx",
                execute_options={
                    "partition_on": partition_on,
                    "partition_num": partition_num,
                },
            )
        else:
            df = pl.read_database_uri(sql, uri=self._uri, engine="connectorx")
        return df.lazy()
