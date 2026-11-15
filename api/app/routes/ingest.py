from fastapi import APIRouter, Depends, HTTPException, Request, status

from app.metrics import INGEST_RUNS, record_ingest
from app.ratelimit import rate_limit
from app.schemas import IngestResponse
from worker.indexer import IngestInProgress, index_documents

router = APIRouter(tags=["ingest"])


@router.post("/ingest", response_model=IngestResponse, dependencies=[Depends(rate_limit("ingest"))])
def ingest(request: Request) -> IngestResponse:
    """Index data/docs. Idempotent: unchanged documents are skipped."""
    s = request.app.state
    try:
        report = index_documents(
            s.db,
            s.embedder,
            s.settings.docs_dir,
            s.settings.chunk_size,
            s.settings.chunk_overlap,
            s.settings.embedding_model,
        )
    except IngestInProgress as exc:
        INGEST_RUNS.labels("conflict").inc()
        raise HTTPException(status.HTTP_409_CONFLICT, detail=str(exc)) from exc
    except FileNotFoundError as exc:
        raise HTTPException(status.HTTP_500_INTERNAL_SERVER_ERROR, detail="docs not found") from exc
    data = report.as_dict()
    record_ingest(data)
    return IngestResponse(**data)
