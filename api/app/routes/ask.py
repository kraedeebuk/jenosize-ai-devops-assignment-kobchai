from fastapi import APIRouter, Depends, Request

from app.metrics import ESTIMATED_TOKENS, PROVIDER_DURATION, RETRIEVAL_DURATION
from app.ratelimit import rate_limit
from app.schemas import AskRequest, AskResponse, SourceOut
from app.services import rag

router = APIRouter(tags=["rag"])


@router.post("/ask", response_model=AskResponse, dependencies=[Depends(rate_limit("ask"))])
def ask(body: AskRequest, request: Request) -> AskResponse:
    s = request.app.state
    result = rag.ask(
        s.db, s.embedder, s.provider, body.query, s.settings.top_k, s.settings.min_score
    )
    RETRIEVAL_DURATION.observe(result.retrieval_ms / 1000)
    PROVIDER_DURATION.labels(result.provider).observe(result.provider_ms / 1000)
    ESTIMATED_TOKENS.labels(result.provider, "prompt").inc(result.est_prompt_tokens)
    ESTIMATED_TOKENS.labels(result.provider, "completion").inc(result.est_completion_tokens)
    return AskResponse(
        answer=result.answer,
        sources=[SourceOut(title=x.title, score=x.score) for x in result.sources],
        latency_ms=result.latency_ms,
        provider=result.provider,
    )
