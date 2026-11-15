"""Prometheus metrics. All names are prefixed `jenie_`.

Token figures are ESTIMATES (characters / 4), not counts from a real provider, and there is no
real LLM behind them: the answer provider is a mock. They are a load/cost *proxy* only.
"""

import math

from prometheus_client import Counter, Histogram

_BUCKETS = (0.005, 0.01, 0.025, 0.05, 0.1, 0.25, 0.5, 1.0, 2.5, 5.0, 10.0)

HTTP_REQUESTS = Counter(
    "jenie_http_requests_total", "HTTP requests handled", ["method", "route", "status"]
)
HTTP_ERRORS = Counter(
    "jenie_http_errors_total", "HTTP responses with status >= 500", ["method", "route", "status"]
)
HTTP_DURATION = Histogram(
    "jenie_http_request_duration_seconds",
    "HTTP request duration",
    ["method", "route"],
    buckets=_BUCKETS,
)
RETRIEVAL_DURATION = Histogram(
    "jenie_rag_retrieval_duration_seconds", "Query embedding + pgvector search", buckets=_BUCKETS
)
PROVIDER_DURATION = Histogram(
    "jenie_answer_provider_duration_seconds",
    "Answer provider call",
    ["provider"],
    buckets=_BUCKETS,
)
ESTIMATED_TOKENS = Counter(
    "jenie_estimated_tokens_total",
    "ESTIMATED tokens (chars/4), not billed usage; provider is a mock",
    ["provider", "kind"],
)
INGEST_FILES = Counter(
    "jenie_ingest_files_total", "Files seen by POST /ingest, by outcome", ["result"]
)
INGEST_CHUNKS = Counter("jenie_ingest_chunks_total", "Chunks created by POST /ingest")
INGEST_RUNS = Counter("jenie_ingest_runs_total", "POST /ingest runs", ["status"])
RATE_LIMITED = Counter(
    "jenie_rate_limited_total", "Requests rejected with 429 by the in-process limiter", ["limiter"]
)


def estimate_tokens(text: str) -> int:
    """Rough token estimate: ~4 characters per token. An approximation only."""
    return math.ceil(len(text) / 4) if text else 0


def record_ingest(report: dict) -> None:
    INGEST_FILES.labels("indexed").inc(report["files_indexed"])
    INGEST_FILES.labels("unchanged").inc(report["files_unchanged"])
    INGEST_FILES.labels("skipped").inc(report["files_skipped"])
    INGEST_FILES.labels("failed").inc(report["failure_count"])
    INGEST_CHUNKS.inc(report["chunks_created"])
    INGEST_RUNS.labels("failures" if report["failure_count"] else "ok").inc()


def init_known_series() -> None:
    """Create known label sets at 0 so the first real event is visible to rate()/increase().

    Prometheus cannot compute an increase for a series whose first sample is already non-zero.
    """
    for method, route in (
        ("POST", "/ask"),
        ("POST", "/ingest"),
        ("GET", "/healthz"),
        ("GET", "/readyz"),
    ):
        HTTP_DURATION.labels(method, route)
        HTTP_REQUESTS.labels(method, route, "200")
    for method, route in (("POST", "/ask"), ("POST", "/ingest"), ("GET", "/readyz")):
        HTTP_ERRORS.labels(method, route, "503")
        HTTP_REQUESTS.labels(method, route, "503")
    HTTP_REQUESTS.labels("POST", "/ask", "422")
    for method, route in (("POST", "/ask"), ("POST", "/ingest")):
        HTTP_REQUESTS.labels(method, route, "429")
    for limiter in ("ask", "ingest"):
        RATE_LIMITED.labels(limiter)
    PROVIDER_DURATION.labels("mock")
    for kind in ("prompt", "completion"):
        ESTIMATED_TOKENS.labels("mock", kind)
    for result in ("indexed", "unchanged", "skipped", "failed"):
        INGEST_FILES.labels(result)
    for status in ("ok", "failures", "conflict"):
        INGEST_RUNS.labels(status)
