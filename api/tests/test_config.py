import pytest
from app.config import Settings
from pydantic import ValidationError


def test_database_url_required(monkeypatch):
    monkeypatch.delenv("DATABASE_URL", raising=False)
    with pytest.raises(ValidationError):
        Settings(_env_file=None)


def test_overlap_must_be_smaller_than_chunk_size():
    with pytest.raises(ValidationError):
        Settings(database_url="postgresql://x", chunk_size=200, chunk_overlap=200, _env_file=None)
