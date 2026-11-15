"""Retrieval-augmented answering: embed query -> pgvector search -> answer provider."""

import time
from dataclasses import dataclass

from app.database.connection import Database
from app.database.models import SearchHit, search_chunks
from app.metrics import estimate_tokens
from app.services.answer_provider import AnswerProvider
from app.services.embedding import Embedder


@dataclass(frozen=True)
class Source:
    title: str
    score: float


@dataclass(frozen=True)
class RagResult:
    answer: str
    provider: str
    sources: list[Source]
    latency_ms: int
    retrieval_ms: float
    provider_ms: float
    est_prompt_tokens: int
    est_completion_tokens: int


def retrieve(
    db: Database, embedder: Embedder, query: str, top_k: int, min_score: float
) -> list[SearchHit]:
    """Return chunks scoring >= min_score, best first. Fetches extra to allow dedupe."""
    q = embedder.embed_query(query)
    with db.connection() as conn:
        hits = search_chunks(conn, q, limit=top_k * 3)
    return [h for h in hits if h.score >= min_score][: top_k * 3]


def unique_sources(hits: list[SearchHit], top_k: int) -> list[Source]:
    """One entry per document (its best chunk score), preserving ranking order."""
    seen: set[str] = set()
    out: list[Source] = []
    for h in hits:
        if h.path in seen:
            continue
        seen.add(h.path)
        out.append(Source(title=h.title, score=round(h.score, 4)))
        if len(out) == top_k:
            break
    return out


def ask(
    db: Database,
    embedder: Embedder,
    provider: AnswerProvider,
    query: str,
    top_k: int,
    min_score: float,
) -> RagResult:
    start = time.perf_counter()
    hits = retrieve(db, embedder, query, top_k, min_score)
    retrieval_ms = (time.perf_counter() - start) * 1000
    provider_start = time.perf_counter()
    answer = provider.answer(query, hits[:top_k])
    provider_ms = (time.perf_counter() - provider_start) * 1000
    prompt_text = query + " ".join(h.content for h in hits[:top_k])
    latency_ms = int(round((time.perf_counter() - start) * 1000))
    return RagResult(
        answer=answer.text,
        provider=answer.provider,
        sources=unique_sources(hits, top_k),
        latency_ms=latency_ms,
        retrieval_ms=retrieval_ms,
        provider_ms=provider_ms,
        est_prompt_tokens=estimate_tokens(prompt_text),
        est_completion_tokens=estimate_tokens(answer.text),
    )
