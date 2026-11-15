import pytest
from app.database.connection import DatabaseUnavailable

from worker.indexer import wait_for_db


class FlakyDb:
    def __init__(self, failures: int) -> None:
        self.calls = 0
        self.failures = failures

    def ensure(self) -> None:
        self.calls += 1
        if self.calls <= self.failures:
            raise DatabaseUnavailable("not yet")


def test_retries_until_available():
    db = FlakyDb(failures=2)
    wait_for_db(db, attempts=5, delay=0, sleep=lambda _: None)
    assert db.calls == 3


def test_gives_up_after_attempts():
    db = FlakyDb(failures=99)
    with pytest.raises(DatabaseUnavailable):
        wait_for_db(db, attempts=3, delay=0, sleep=lambda _: None)
    assert db.calls == 3
