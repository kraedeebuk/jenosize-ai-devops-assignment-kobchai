import pytest

from worker.chunking import chunk_text


def test_empty_returns_no_chunks():
    assert chunk_text("") == []
    assert chunk_text("  \n\n  ") == []


def test_short_text_single_chunk():
    assert chunk_text("hello world", 100, 10) == ["hello world"]


def test_long_text_respects_size_and_overlap():
    text = "\n\n".join(f"Paragraph number {i} " + "word " * 30 for i in range(10))
    chunks = chunk_text(text, chunk_size=300, overlap=50)
    assert len(chunks) > 1
    assert all(len(c) <= 300 + 50 + 2 for c in chunks)
    for prev, nxt in zip(chunks, chunks[1:], strict=False):
        assert prev[-50:].strip() in nxt  # overlap carried forward


def test_giant_paragraph_is_hard_split():
    chunks = chunk_text("x" * 1000, chunk_size=200, overlap=0)
    assert len(chunks) == 5
    assert "".join(chunks) == "x" * 1000


def test_invalid_params():
    with pytest.raises(ValueError):
        chunk_text("a", 100, 100)
    with pytest.raises(ValueError):
        chunk_text("a", 0, 0)
