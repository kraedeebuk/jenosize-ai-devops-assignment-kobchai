import hashlib
import os
import re
from pathlib import Path

import numpy as np
import psycopg
import pytest
from app.config import Settings
from app.database.connection import Database
from app.main import create_app
from fastapi.testclient import TestClient

DOCS = Path(__file__).resolve().parents[2] / "data" / "docs"
DIM = 384


class FakeEmbedder:
    """Deterministic bag-of-words hashing embedder: no model download, real vector math."""

    dim = DIM

    def _vec(self, text: str) -> np.ndarray:
        v = np.zeros(DIM, dtype=np.float32)
        for w in re.findall(r"[a-z]+", text.lower()):
            if len(w) > 3:
                v[int(hashlib.md5(w.encode()).hexdigest(), 16) % DIM] += 1.0  # noqa: S324
        n = np.linalg.norm(v)
        return v / n if n else v

    def embed_passages(self, texts):
        return [self._vec(t) for t in texts]

    def embed_query(self, text):
        return self._vec(text)


@pytest.fixture(scope="session")
def db_url() -> str:
    url = os.environ.get("TEST_DATABASE_URL")
    if not url:
        pytest.skip("TEST_DATABASE_URL not set (needs PostgreSQL with pgvector)")
    return url


@pytest.fixture
def settings(db_url, tmp_path) -> Settings:
    return Settings(database_url=db_url, docs_dir=str(DOCS), min_score=0.4, _env_file=None)


@pytest.fixture
def db(settings):
    database = Database(settings.database_url, settings.embedding_dim)
    database.ensure()
    with psycopg.connect(settings.database_url, autocommit=True) as c:
        c.execute("TRUNCATE documents CASCADE")
    yield database
    database.close()


@pytest.fixture
def client(settings, db):
    app = create_app(settings=settings, embedder=FakeEmbedder(), db=db)
    with TestClient(app) as c:
        yield c
