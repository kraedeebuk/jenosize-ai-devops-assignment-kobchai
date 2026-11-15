"""Schema and SQL for documents / chunks (pgvector)."""

from dataclasses import dataclass

import psycopg

# Fixed keys for pg advisory locks (schema bootstrap, ingestion).
SCHEMA_LOCK_KEY = 726001
INGEST_LOCK_KEY = 726002


@dataclass(frozen=True)
class SearchHit:
    title: str
    path: str
    content: str
    score: float  # cosine similarity in [-1, 1]; 1 - cosine distance


def init_schema(conn: psycopg.Connection, dim: int) -> None:
    """Create extension/tables if missing. `conn` must be in autocommit mode."""
    if not isinstance(dim, int) or dim <= 0:
        raise ValueError("embedding dimension must be a positive integer")
    conn.execute("SELECT pg_advisory_lock(%s)", (SCHEMA_LOCK_KEY,))
    try:
        conn.execute("CREATE EXTENSION IF NOT EXISTS vector")
        conn.execute(
            """
            CREATE TABLE IF NOT EXISTS documents (
                id           TEXT PRIMARY KEY,
                path         TEXT NOT NULL UNIQUE,
                title        TEXT NOT NULL,
                content_hash TEXT NOT NULL,
                indexed_at   TIMESTAMPTZ NOT NULL DEFAULT now()
            )
            """
        )
        conn.execute(
            f"""
            CREATE TABLE IF NOT EXISTS chunks (
                id          BIGSERIAL PRIMARY KEY,
                doc_id      TEXT NOT NULL REFERENCES documents(id) ON DELETE CASCADE,
                chunk_index INT NOT NULL,
                content     TEXT NOT NULL,
                embedding   vector({dim}) NOT NULL,
                UNIQUE (doc_id, chunk_index)
            )
            """  # noqa: S608 - dim is a validated int
        )
        conn.execute(
            "CREATE INDEX IF NOT EXISTS chunks_embedding_idx "
            "ON chunks USING hnsw (embedding vector_cosine_ops)"
        )
        row = conn.execute(
            "SELECT atttypmod FROM pg_attribute "
            "WHERE attrelid = 'chunks'::regclass AND attname = 'embedding'"
        ).fetchone()
        if row and row[0] != dim:
            raise RuntimeError(
                f"chunks.embedding has dimension {row[0]} but EMBEDDING_DIM={dim}; "
                "use a new database or drop the chunks table before changing models"
            )
    finally:
        conn.execute("SELECT pg_advisory_unlock(%s)", (SCHEMA_LOCK_KEY,))


def get_document_hash(conn: psycopg.Connection, doc_id: str) -> str | None:
    row = conn.execute("SELECT content_hash FROM documents WHERE id = %s", (doc_id,)).fetchone()
    return row[0] if row else None


def replace_document(
    conn: psycopg.Connection,
    doc_id: str,
    path: str,
    title: str,
    content_hash: str,
    chunks: list[str],
    embeddings: list,
) -> None:
    """Atomically (re)write one document and its chunks."""
    with conn.transaction():
        conn.execute(
            """
            INSERT INTO documents (id, path, title, content_hash, indexed_at)
            VALUES (%s, %s, %s, %s, now())
            ON CONFLICT (id) DO UPDATE
               SET path = EXCLUDED.path, title = EXCLUDED.title,
                   content_hash = EXCLUDED.content_hash, indexed_at = now()
            """,
            (doc_id, path, title, content_hash),
        )
        conn.execute("DELETE FROM chunks WHERE doc_id = %s", (doc_id,))
        with conn.cursor() as cur:
            cur.executemany(
                "INSERT INTO chunks (doc_id, chunk_index, content, embedding) "
                "VALUES (%s, %s, %s, %s)",
                [
                    (doc_id, i, text, emb)
                    for i, (text, emb) in enumerate(zip(chunks, embeddings, strict=True))
                ],
            )


def delete_documents_not_in(conn: psycopg.Connection, keep_ids: list[str]) -> int:
    with conn.transaction():
        cur = conn.execute("DELETE FROM documents WHERE NOT (id = ANY(%s))", (keep_ids,))
        return cur.rowcount


def search_chunks(conn: psycopg.Connection, query_embedding, limit: int) -> list[SearchHit]:
    rows = conn.execute(
        """
        SELECT d.title, d.path, c.content, 1 - (c.embedding <=> %s) AS score
        FROM chunks c JOIN documents d ON d.id = c.doc_id
        ORDER BY c.embedding <=> %s
        LIMIT %s
        """,
        (query_embedding, query_embedding, limit),
    ).fetchall()
    return [SearchHit(title=r[0], path=r[1], content=r[2], score=float(r[3])) for r in rows]


def count_rows(conn: psycopg.Connection) -> tuple[int, int]:
    docs = conn.execute("SELECT count(*) FROM documents").fetchone()[0]
    chunks = conn.execute("SELECT count(*) FROM chunks").fetchone()[0]
    return docs, chunks
