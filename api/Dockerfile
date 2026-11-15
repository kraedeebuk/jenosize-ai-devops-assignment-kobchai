# syntax=docker/dockerfile:1
# Build context is the REPO ROOT:  docker build -f api/Dockerfile .
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
COPY api/requirements.txt api/requirements.txt
RUN pip install -r api/requirements.txt

# Bake the embedding model into the image so runtime needs no network access.
ARG EMBEDDING_MODEL=BAAI/bge-small-en-v1.5
RUN python -c "from fastembed import TextEmbedding; TextEmbedding(model_name='${EMBEDDING_MODEL}', cache_dir='/opt/fastembed')" && chmod -R a+rX /opt/fastembed \
 && pip uninstall -y pip

FROM python:3.12-slim
ENV PYTHONUNBUFFERED=1 PYTHONDONTWRITEBYTECODE=1 \
    PATH="/opt/venv/bin:$PATH" PYTHONPATH=/srv \
    FASTEMBED_CACHE_DIR=/opt/fastembed HF_HUB_OFFLINE=1 \
    DOCS_DIR=/srv/data/docs
# Apply Debian security updates available at build time (the base image can lag), then drop pip:
# it is not needed at runtime and removing it shrinks the attack surface.
RUN apt-get update \
 && apt-get upgrade -y --no-install-recommends \
 && rm -rf /var/lib/apt/lists/* \
 && python -m pip uninstall -y pip setuptools wheel
RUN groupadd --system --gid 10001 app \
 && useradd --system --uid 10001 --gid app --no-create-home --shell /usr/sbin/nologin app
COPY --from=builder /opt/venv /opt/venv
COPY --from=builder /opt/fastembed /opt/fastembed
WORKDIR /srv
# The API imports worker.indexer for POST /ingest, so both packages ship in the image.
COPY api/app ./app
COPY worker ./worker
COPY data/docs ./data/docs
USER 10001:10001
EXPOSE 8000
HEALTHCHECK --interval=15s --timeout=3s --start-period=30s --retries=3 \
  CMD ["python", "-c", "import urllib.request,sys; sys.exit(0 if urllib.request.urlopen('http://127.0.0.1:8000/healthz', timeout=2).status == 200 else 1)"]
CMD ["uvicorn", "app.main:create_app", "--factory", "--host", "0.0.0.0", "--port", "8000", "--timeout-graceful-shutdown", "20", "--no-access-log"]
