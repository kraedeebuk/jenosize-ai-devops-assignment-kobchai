from typing import Annotated

from pydantic import BaseModel, Field, StringConstraints


class AskRequest(BaseModel):
    query: Annotated[str, StringConstraints(strip_whitespace=True, min_length=1, max_length=1000)]


class SourceOut(BaseModel):
    title: str
    score: float


class AskResponse(BaseModel):
    answer: str
    sources: list[SourceOut]
    latency_ms: int
    provider: str = Field(description="Answer provider; 'mock' means no real LLM was used")


class IngestResponse(BaseModel):
    files_found: int
    files_indexed: int
    files_unchanged: int
    files_skipped: int
    chunks_created: int
    documents_removed: int
    failure_count: int
    failures: list[dict]
