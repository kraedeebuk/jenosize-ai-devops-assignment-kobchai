"""Acceptance test with the real FastEmbed model (slow: downloads ~130MB on first run)."""

import pytest
from app.main import create_app
from app.services.embedding import FastEmbedEmbedder
from fastapi.testclient import TestClient

pytestmark = pytest.mark.slow


@pytest.fixture(scope="module")
def real_embedder(tmp_path_factory):
    return FastEmbedEmbedder("BAAI/bge-small-en-v1.5", 384, ".fastembed_cache")


def test_real_model_end_to_end(settings, db, real_embedder):
    settings = settings.model_copy(update={"min_score": 0.6})
    with TestClient(create_app(settings=settings, embedder=real_embedder, db=db)) as c:
        assert c.post("/ingest").json()["files_indexed"] == 12
        body = c.post("/ask", json={"query": "How do I reset my password?"}).json()
        assert body["sources"][0]["title"] == "Password Reset Guide"
        print([(s["title"], s["score"]) for s in body["sources"]], body["latency_ms"])
