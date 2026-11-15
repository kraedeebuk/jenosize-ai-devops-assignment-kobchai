# syntax=docker/dockerfile:1
# One-shot indexer. Build context is the REPO ROOT:  docker build -f worker/Dockerfile .
FROM python:3.12-slim AS builder
ENV PIP_NO_CACHE_DIR=1 PIP_DISABLE_PIP_VERSION_CHECK=1
WORKDIR /build
RUN python -m venv /opt/venv
ENV PATH="/opt/venv/bin:$PATH"
# worker/requirements.txt includes ../api/requirements.txt
COPY api/requirements.txt api/requirements.txt
COPY worker/requirements.txt worker/requirements.txt
RUN pip install -r worker/requirements.txt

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
COPY api/app ./app
COPY worker ./worker
COPY data/docs ./data/docs
USER 10001:10001
# No HEALTHCHECK on purpose: this is a run-to-completion job, not a long-lived service.
CMD ["python", "-m", "worker.indexer"]
