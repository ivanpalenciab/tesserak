"""Pool de conexiones PostgreSQL con psycopg3."""

from __future__ import annotations

from collections.abc import Iterator
from contextlib import contextmanager
from typing import Any

import psycopg
from psycopg.rows import dict_row
from psycopg_pool import ConnectionPool


class Database:
    """Administrador del pool de conexiones PostgreSQL para el servidor MCP."""

    def __init__(
        self,
        dsn: str,
        *,
        min_size: int = 1,
        max_size: int = 10,
    ) -> None:
        self._dsn = dsn
        self._pool = ConnectionPool(
            conninfo=dsn,
            min_size=min_size,
            max_size=max_size,
            kwargs={"row_factory": dict_row},
            open=True,
        )

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection[dict[str, Any]]]:
        """Entrega una conexión del pool con row_factory=dict_row."""
        with self._pool.connection() as conn:
            yield conn

    def ping(self) -> bool:
        """Verifica conectividad real con PostgreSQL (SELECT 1)."""
        try:
            with self.connection() as conn:
                with conn.cursor() as cur:
                    cur.execute("SELECT 1 AS ok")
                    row = cur.fetchone()
                    return bool(row and row.get("ok") == 1)
        except Exception:
            return False

    def close(self) -> None:
        """Cierra ordenadamente el pool de conexiones."""
        self._pool.close()
