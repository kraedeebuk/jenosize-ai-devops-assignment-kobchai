import psycopg


def test_healthz(client):
    assert client.get("/healthz").json() == {"status": "ok"}
    assert client.get("/readyz").status_code == 200


def test_ingest_indexes_and_is_idempotent(client, settings):
    first = client.post("/ingest").json()
    assert first["files_found"] == 12
    assert first["files_indexed"] == 12 and first["chunks_created"] >= 12
    assert first["failure_count"] == 0

    second = client.post("/ingest").json()
    assert second["files_indexed"] == 0 and second["files_unchanged"] == 12
    assert second["chunks_created"] == 0

    with psycopg.connect(settings.database_url) as c:
        docs = c.execute("SELECT count(*) FROM documents").fetchone()[0]
        chunks = c.execute("SELECT count(*) FROM chunks").fetchone()[0]
    assert docs == 12 and chunks == first["chunks_created"]


def test_ask_returns_real_sources_and_latency(client):
    client.post("/ingest")
    r = client.post("/ask", json={"query": "How do I reset my password?"})
    assert r.status_code == 200
    body = r.json()
    assert body["sources"][0]["title"] == "Password Reset Guide"
    assert 0 < body["sources"][0]["score"] <= 1
    assert body["latency_ms"] >= 0
    assert body["provider"] == "mock" and "MOCK" in body["answer"]
    titles = [s["title"] for s in body["sources"]]
    assert len(titles) == len(set(titles))


def test_ask_unrelated_query_has_no_sources(client):
    client.post("/ingest")
    r = client.post("/ask", json={"query": "zzzz qqqq xxxx"})
    assert r.status_code == 200
    assert r.json()["sources"] == []
    assert "could not find" in r.json()["answer"]


def test_ask_validation(client):
    assert client.post("/ask", json={"query": "   "}).status_code == 422
    assert client.post("/ask", json={}).status_code == 422
    assert client.post("/ask", json={"query": "a" * 1001}).status_code == 422


def test_reindex_on_change_and_prune(client, settings, tmp_path):
    (tmp_path / "a.md").write_text("# Alpha\n\nAlpha content about widgets.")
    (tmp_path / "b.md").write_text("# Beta\n\nBeta content about gadgets.")
    (tmp_path / "empty.md").write_text("   ")
    (tmp_path / "bad.md").write_bytes(b"\xff\xfe\x00bad")
    (tmp_path / "note.txt").write_text("ignored: unsupported extension")
    client.app.state.settings = settings.model_copy(update={"docs_dir": str(tmp_path)})

    r1 = client.post("/ingest").json()
    assert r1["files_found"] == 4 and r1["files_indexed"] == 2
    assert r1["files_skipped"] == 1 and r1["failure_count"] == 1

    (tmp_path / "a.md").write_text("# Alpha\n\nChanged text about widgets.")
    (tmp_path / "b.md").unlink()
    r2 = client.post("/ingest").json()
    assert r2["files_indexed"] == 1 and r2["documents_removed"] == 1


def test_readyz_503_when_db_down(settings):
    from app.database.connection import Database
    from app.main import create_app
    from conftest import FakeEmbedder
    from fastapi.testclient import TestClient

    dead = Database("postgresql://u:p@127.0.0.1:1/none?connect_timeout=1", 384)
    app = create_app(settings=settings, embedder=FakeEmbedder(), db=dead)
    with TestClient(app) as c:
        assert c.get("/healthz").status_code == 200  # liveness unaffected
        assert c.get("/readyz").status_code == 503
        assert c.post("/ask", json={"query": "hi"}).status_code == 503
