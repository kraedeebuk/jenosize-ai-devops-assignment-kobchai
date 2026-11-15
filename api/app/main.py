"""FastAPI application factory. Run with: uvicorn app.main:create_app --factory"""

import logging
from contextlib import asynccontextmanager

from fastapi import FastAPI, Request
from fastapi.responses import JSONResponse

from app.config import Settings, get_settings
from app.database.connection import Database, DatabaseUnavailable
from app.logging_config import setup_logging
from app.metrics import init_known_series
from app.middleware import RequestContextMiddleware
from app.ratelimit import SlidingWindowLimiter
from app.routes import ask, health, ingest, metrics
from app.services.answer_provider import build_provider
from app.services.embedding import Embedder, FastEmbedEmbedder

log = logging.getLogger("jenie.api")


def create_app(
    settings: Settings | None = None,
    embedder: Embedder | None = None,
    db: Database | None = None,
) -> FastAPI:
    settings = settings or get_settings()
    setup_logging(settings.log_level, service="jenie-api")
    init_known_series()
    embedder = embedder or FastEmbedEmbedder(
        settings.embedding_model, settings.embedding_dim, settings.fastembed_cache_dir
    )
    db = db or Database(settings.database_url, settings.embedding_dim)

    @asynccontextmanager
    async def lifespan(app: FastAPI):
        if hasattr(embedder, "warmup"):
            embedder.warmup()  # fail fast on a bad model/dimension
        try:
            db.ensure()
        except DatabaseUnavailable:
            log.warning("database not reachable at startup; will retry on demand")
        yield
        db.close()

    app = FastAPI(
        title="Jenie Helpdesk AI",
        version="0.1.0",
        description="RAG helpdesk demo. Answers come from a MOCK provider, not a real LLM.",
        lifespan=lifespan,
    )
    app.state.settings = settings
    app.state.embedder = embedder
    app.state.db = db
    app.state.provider = build_provider(settings.llm_provider)
    log.info("answer provider: %s", settings.llm_provider)
    app.state.limiters = (
        {
            "ask": SlidingWindowLimiter(
                settings.rate_limit_ask_per_minute, max_keys=settings.rate_limit_max_clients
            ),
            "ingest": SlidingWindowLimiter(
                settings.rate_limit_ingest_per_minute, max_keys=settings.rate_limit_max_clients
            ),
        }
        if settings.rate_limit_enabled
        else {}
    )

    @app.exception_handler(DatabaseUnavailable)
    async def _db_down(_: Request, __: DatabaseUnavailable) -> JSONResponse:
        return JSONResponse(status_code=503, content={"detail": "database unavailable"})

    app.include_router(health.router)
    app.include_router(ingest.router)
    app.include_router(ask.router)
    app.include_router(metrics.router)
    app.add_middleware(RequestContextMiddleware)
    return app
