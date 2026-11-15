import json
import logging

import pytest
from app.config import Settings
from app.database.connection import Database
from app.logging_config import JsonFormatter, request_id_var
from app.main import create_app
from app.metrics import estimate_tokens
from fastapi.testclient import TestClient
from tests.conftest import FakeEmbedder

UNREACHABLE = "postgresql://u:p@127.0.0.1:1/none"  # nothing listens; fine for DB-free routes


@pytest.fixture
def nodb_client():
    s = Settings(database_url=UNREACHABLE, _env_file=None)
    app = create_app(settings=s, embedder=FakeEmbedder(), db=Database(UNREACHABLE, s.embedding_dim))
    with TestClient(app) as c:
        yield c


def _metric(text: str, prefix: str) -> float:
    for line in text.splitlines():
        if line.startswith(prefix):
            return float(line.rsplit(" ", 1)[1])
    return 0.0


def test_estimate_tokens_is_chars_over_four():
    assert estimate_tokens("") == 0
    assert estimate_tokens("abcd") == 1
    assert estimate_tokens("abcde") == 2


def test_json_formatter_fields_and_redaction():
    rec = logging.LogRecord("jenie.x", logging.INFO, __file__, 1, "hello %s", ("w",), None)
    rec.password = "hunter2"  # noqa: S105
    rec.route = "/ask"
    token = request_id_var.set("rid-12345678")
    try:
        out = json.loads(JsonFormatter("svc").format(rec))
    finally:
        request_id_var.reset(token)
    assert out["message"] == "hello w" and out["service"] == "svc" and out["level"] == "INFO"
    assert out["request_id"] == "rid-12345678" and out["route"] == "/ask"
    assert out["password"] == "[REDACTED]" and "hunter2" not in json.dumps(out)
    assert out["timestamp"].endswith("+00:00")


def test_request_id_generated_and_echoed(nodb_client):
    r = nodb_client.get("/healthz")
    assert len(r.headers["X-Request-ID"]) == 32
    r = nodb_client.get("/healthz", headers={"X-Request-ID": "client-supplied-123"})
    assert r.headers["X-Request-ID"] == "client-supplied-123"
    r = nodb_client.get("/healthz", headers={"X-Request-ID": "bad id\twith junk"})
    assert r.headers["X-Request-ID"] != "bad id\twith junk"


def test_metrics_endpoint_counts_by_route_template(nodb_client):
    before = nodb_client.get("/metrics").text
    nodb_client.get("/healthz")
    nodb_client.get("/does-not-exist-abc")
    after = nodb_client.get("/metrics").text
    ok = 'jenie_http_requests_total{method="GET",route="/healthz",status="200"}'
    assert _metric(after, ok) == _metric(before, ok) + 1
    # unknown paths collapse to one label value (bounded cardinality), raw path never a label
    assert 'route="unmatched"' in after and "does-not-exist-abc" not in after
    assert "jenie_http_request_duration_seconds_bucket" in after
    assert "ESTIMATED" in after  # token metric help text says it is an estimate


def test_server_errors_counted(nodb_client):
    key = 'jenie_http_errors_total{method="GET",route="/readyz",status="503"}'
    before = _metric(nodb_client.get("/metrics").text, key)
    assert nodb_client.get("/readyz").status_code == 503  # DB unreachable
    assert _metric(nodb_client.get("/metrics").text, key) == before + 1


def test_ask_and_ingest_record_domain_metrics(client):
    def snap():
        return client.get("/metrics").text

    b = snap()
    client.post("/ingest")
    client.post("/ask", json={"query": "How do I reset my password?"})
    a = snap()
    for name in (
        "jenie_rag_retrieval_duration_seconds_count",
        "jenie_answer_provider_duration_seconds_count",
        'jenie_ingest_files_total{result="indexed"}',
        "jenie_ingest_chunks_total",
        'jenie_estimated_tokens_total{kind="prompt",provider="mock"}',
        'jenie_estimated_tokens_total{kind="completion",provider="mock"}',
    ):
        assert _metric(a, name) > _metric(b, name), name


def test_ask_logs_request_id_without_query_text(client, caplog):
    secret_query = "my-very-private-question-text"
    with caplog.at_level(logging.INFO):
        r = client.post("/ask", json={"query": secret_query})
    rid = r.headers["X-Request-ID"]
    access = [x for x in caplog.records if x.name == "jenie.access"]
    assert access and access[-1].route == "/ask" and access[-1].status == 200
    assert all(secret_query not in x.getMessage() for x in caplog.records)
    assert rid  # echoed to the client for correlation
