"""Document indexer: Markdown -> chunks -> embeddings -> pgvector. Idempotent.

Shared by the API (`POST /ingest`) and runnable as a one-shot job:
    python -m worker.indexer
"""

import hashlib
import logging
import time
from dataclasses import asdict, dataclass, field
from pathlib import Path

from app.database.connection import Database, DatabaseUnavailable
from app.database.models import (
    INGEST_LOCK_KEY,
    delete_documents_not_in,
    get_document_hash,
    replace_document,
)
from app.services.embedding import Embedder

from worker.chunking import chunk_text

log = logging.getLogger("jenie.indexer")

MAX_FILE_BYTES = 1_000_000


class IngestInProgress(Exception):
    """Another ingestion run holds the lock."""


@dataclass
class IngestReport:
    files_found: int = 0
    files_indexed: int = 0
    files_unchanged: int = 0
    files_skipped: int = 0  # empty / unsupported
    chunks_created: int = 0
    documents_removed: int = 0
    failures: list[dict] = field(default_factory=list)

    def as_dict(self) -> dict:
        d = asdict(self)
        d["failure_count"] = len(self.failures)
        return d


def doc_id_for(rel_path: str) -> str:
    """Stable ID derived from the path relative to the docs dir."""
    return hashlib.sha256(rel_path.encode()).hexdigest()[:16]


def extract_title(text: str, fallback: str) -> str:
    for line in text.splitlines():
        stripped = line.strip()
        if stripped.startswith("# "):
            return stripped[2:].strip() or fallback
    return fallback


def discover(docs_dir: Path) -> list[Path]:
    return sorted(p for p in docs_dir.rglob("*") if p.is_file() and p.suffix.lower() == ".md")


def index_documents(
    db: Database,
    embedder: Embedder,
    docs_dir: str | Path,
    chunk_size: int,
    chunk_overlap: int,
    model_name: str,
    prune: bool = True,
) -> IngestReport:
    root = Path(docs_dir)
    if not root.is_dir():
        raise FileNotFoundError(f"docs directory not found: {root}")

    report = IngestReport()
    paths = discover(root)
    report.files_found = len(paths)
    seen_ids: list[str] = []

    with db.connection() as conn:
        # Session-level advisory lock: only one ingestion at a time across replicas.
        # Autocommit: every statement/`conn.transaction()` block commits on its own, so a
        # failure on one file can never roll back another file's completed work.
        conn.autocommit = True
        locked = conn.execute("SELECT pg_try_advisory_lock(%s)", (INGEST_LOCK_KEY,)).fetchone()[0]
        if not locked:
            conn.autocommit = False
            raise IngestInProgress("another ingestion is already running")
        try:
            for path in paths:
                rel = path.relative_to(root).as_posix()
                doc_id = doc_id_for(rel)
                try:
                    if path.stat().st_size > MAX_FILE_BYTES:
                        raise ValueError("file too large")
                    text = path.read_text(encoding="utf-8")
                    if not text.strip():
                        report.files_skipped += 1
                        log.warning("skipping empty document", extra={"doc": rel})
                        continue
                    title = extract_title(text, fallback=path.stem.replace("-", " ").title())
                    # Hash covers content AND indexing config so config changes re-index.
                    fingerprint = f"{model_name}|{chunk_size}|{chunk_overlap}|{title}|{text}"
                    content_hash = hashlib.sha256(fingerprint.encode()).hexdigest()
                    if get_document_hash(conn, doc_id) == content_hash:
                        seen_ids.append(doc_id)
                        report.files_unchanged += 1
                        continue
                    chunks = chunk_text(text, chunk_size, chunk_overlap)
                    embeddings = embedder.embed_passages([f"{title}\n\n{c}" for c in chunks])
                    replace_document(conn, doc_id, rel, title, content_hash, chunks, embeddings)
                    seen_ids.append(doc_id)
                    report.files_indexed += 1
                    report.chunks_created += len(chunks)
                except Exception as exc:  # noqa: BLE001 - one bad file must not stop the run
                    # Keep previously indexed version (if any) rather than deleting it.
                    if get_document_hash(conn, doc_id) is not None:
                        seen_ids.append(doc_id)
                    report.failures.append({"file": rel, "error": type(exc).__name__})
                    log.error("failed to index document", extra={"doc": rel, "error": str(exc)})
            if prune:
                report.documents_removed = delete_documents_not_in(conn, seen_ids)
        finally:
            conn.execute("SELECT pg_advisory_unlock(%s)", (INGEST_LOCK_KEY,))
            conn.autocommit = False
    return report


def wait_for_db(db: Database, attempts: int = 10, delay: float = 3.0, sleep=time.sleep) -> None:
    """Bounded retry so a one-shot run survives PostgreSQL still starting."""
    for attempt in range(1, attempts + 1):
        try:
            db.ensure()
            return
        except DatabaseUnavailable as exc:
            if attempt == attempts:
                raise
            log.warning("database not ready (attempt %d/%d): %s", attempt, attempts, exc)
            sleep(delay)


def main() -> int:
    from app.config import get_settings
    from app.logging_config import setup_logging
    from app.services.embedding import FastEmbedEmbedder

    settings = get_settings()
    setup_logging(settings.log_level, service="jenie-worker")
    db = Database(settings.database_url, settings.embedding_dim)
    embedder = FastEmbedEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.fastembed_cache_dir
    )
    try:
        wait_for_db(db)
        report = index_documents(
            db,
            embedder,
            settings.docs_dir,
            settings.chunk_size,
            settings.chunk_overlap,
            settings.embedding_model,
        )
    finally:
        db.close()
    print(report.as_dict())
    return 1 if report.failures else 0


if __name__ == "__main__":
    raise SystemExit(main())
