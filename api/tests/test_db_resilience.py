import time

import pytest
from app.database.connection import Database, DatabaseUnavailable

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none"


def test_pool_is_configured_to_fail_fast_and_reconnect_quickly(db):
    pool = db._pool
    assert pool.timeout <= 3  # a request gets 503 within ~3s when the DB is down
    assert pool.reconnect_timeout <= 5  # caps psycopg_pool's exponential backoff


def test_unreachable_database_raises_quickly():
    d = Database(UNREACHABLE, 384)
    start = time.perf_counter()
    with pytest.raises(DatabaseUnavailable):
        d.ensure()
    assert time.perf_counter() - start < 5
