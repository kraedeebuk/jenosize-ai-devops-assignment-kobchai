"""PostgreSQL connection handling: schema bootstrap + lazily opened connection pool."""

import logging
import threading
from collections.abc import Iterator
from contextlib import contextmanager

import psycopg
from pgvector.psycopg import register_vector
from psycopg_pool import ConnectionPool, PoolTimeout

from app.database.models import init_schema

log = logging.getLogger("jenie.db")


class DatabaseUnavailable(Exception):
    """Raised when PostgreSQL cannot be reached."""


def _configure(conn: psycopg.Connection) -> None:
    register_vector(conn)
    conn.commit()


class Database:
    """Opens the pool lazily so the API process can start (liveness) before the DB is up."""

    def __init__(
        self,
        url: str,
        dim: int,
        max_size: int = 10,
        acquire_timeout: float = 2.5,
        connect_timeout: int = 2,
    ) -> None:
        self._url = url
        self._dim = dim
        self._max_size = max_size
        # Fail fast: with the DB down, a request gets a 503 after ~acquire_timeout seconds.
        self._acquire_timeout = acquire_timeout
        self._connect_timeout = connect_timeout
        self._pool: ConnectionPool | None = None
        self._lock = threading.Lock()

    def ensure(self) -> None:
        if self._pool is not None:
            return
        with self._lock:
            if self._pool is not None:
                return
            try:
                with psycopg.connect(
                    self._url, connect_timeout=self._connect_timeout, autocommit=True
                ) as conn:
                    init_schema(conn, self._dim)
                pool = ConnectionPool(
                    self._url,
                    min_size=1,
                    max_size=self._max_size,
                    configure=_configure,
                    kwargs={"connect_timeout": self._connect_timeout},
                    # Validate a connection when it is handed out, so connections that died in a
                    # server restart are discarded instead of failing a user request.
                    check=ConnectionPool.check_connection,
                    # psycopg_pool reconnects with exponential backoff (1s, 2s, 4s, ...) capped
                    # by reconnect_timeout (default 300s). After a DB outage that left retries
                    # 30s+ apart, so recovery took 25-30s. A short cap restarts the backoff
                    # every few seconds, so recovery follows the DB within ~3s.
                    reconnect_timeout=3.0,
                    open=False,
                    timeout=self._acquire_timeout,
                )
                pool.open(wait=True, timeout=self._connect_timeout + 1)
            except (psycopg.OperationalError, PoolTimeout) as exc:
                raise DatabaseUnavailable(str(exc).splitlines()[0]) from exc
            self._pool = pool
            log.info("database ready")

    @contextmanager
    def connection(self) -> Iterator[psycopg.Connection]:
        self.ensure()
        pool = self._pool
        if pool is None:
            raise DatabaseUnavailable("pool closed")
        try:
            with pool.connection() as conn:
                yield conn
        except (psycopg.OperationalError, PoolTimeout) as exc:
            raise DatabaseUnavailable(str(exc).splitlines()[0]) from exc

    def ping(self) -> bool:
        try:
            with self.connection() as conn:
                conn.execute("SELECT 1")
            return True
        except DatabaseUnavailable:
            return False

    def close(self) -> None:
        if self._pool is not None:
            self._pool.close()
            self._pool = None
