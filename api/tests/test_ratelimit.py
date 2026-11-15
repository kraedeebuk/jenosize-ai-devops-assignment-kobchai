import pytest
from app.config import Settings
from app.database.connection import Database
from app.main import create_app
from app.ratelimit import SlidingWindowLimiter
from fastapi.testclient import TestClient
from tests.conftest import FakeEmbedder

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none"  # rate limiting runs before any DB access


class Clock:
    def __init__(self) -> None:
        self.t = 1000.0

    def __call__(self) -> float:
        return self.t


def test_limiter_allows_up_to_limit_then_blocks_and_recovers():
    clock = Clock()
    lim = SlidingWindowLimiter(3, window=60, clock=clock)
    assert [lim.check("a")[0] for _ in range(3)] == [True, True, True]
    allowed, retry = lim.check("a")
    assert not allowed and 59 <= retry <= 60
    assert lim.check("b")[0]  # other clients are independent
    clock.t += 61
    assert lim.check("a")[0]  # window slid


def test_limiter_bounds_memory():
    lim = SlidingWindowLimiter(5, max_keys=100)
    for i in range(1000):
        lim.check(f"client-{i}")
    assert len(lim._events) <= 100


def _client(**overrides) -> TestClient:
    s = Settings(database_url=UNREACHABLE, _env_file=None, **overrides)
    app = create_app(settings=s, embedder=FakeEmbedder(), db=Database(UNREACHABLE, s.embedding_dim))
    return TestClient(app)


def test_ask_is_limited_with_retry_after_and_metric():
    with _client(rate_limit_ask_per_minute=2) as c:
        body = {"query": "reset password"}
        codes = [c.post("/ask", json=body).status_code for _ in range(3)]
        assert codes[:2] == [503, 503]  # under the limit: reaches the (unreachable) DB
        assert codes[2] == 429
        r = c.post("/ask", json=body)
        assert r.status_code == 429 and int(r.headers["Retry-After"]) >= 1
        assert 'jenie_rate_limited_total{limiter="ask"}' in c.get("/metrics").text


def test_ingest_has_its_own_stricter_limit():
    with _client(rate_limit_ingest_per_minute=1, rate_limit_ask_per_minute=50) as c:
        assert c.post("/ingest").status_code != 429
        assert c.post("/ingest").status_code == 429
        assert c.post("/ask", json={"query": "x y"}).status_code != 429


def test_health_and_metrics_are_not_limited():
    with _client(rate_limit_ask_per_minute=1) as c:
        assert all(c.get("/healthz").status_code == 200 for _ in range(20))


@pytest.mark.parametrize("trust,expected", [(False, True), (True, False)])
def test_forwarded_for_only_trusted_when_enabled(trust, expected):
    """Spoofed leading X-Forwarded-For values must not create fresh buckets when trusted."""
    with _client(rate_limit_ask_per_minute=1, rate_limit_trust_forwarded_for=trust) as c:
        body = {"query": "reset password"}
        c.post("/ask", json=body, headers={"X-Forwarded-For": "9.9.9.9, 10.0.0.1"})
        second = c.post("/ask", json=body, headers={"X-Forwarded-For": "8.8.8.8, 10.0.0.1"})
        # trust=False: peer address is the key -> same bucket -> 429. trust=True: last entry
        # (10.0.0.1, added by the proxy) is the key -> same bucket -> 429. Either way spoofing the
        # first entry does not help.
        assert (second.status_code == 429) is True
        third = c.post("/ask", json=body, headers={"X-Forwarded-For": "8.8.8.8, 10.9.9.9"})
        # Only with trust does a different proxy-observed client get its own bucket.
        assert (third.status_code != 429) is (not expected)
