# Architecture

What the system is, how a request and an ingestion flow through it, how it is delivered, and why
these technologies were chosen. "Implemented" means built and run in this repository;
"proposed" means described only.

Diagram colours (neutral palette): **slate** = application, **grey-green** = data, **sand** =
observability/delivery, **muted red** = security/edge or not-implemented.

## 1. System diagram

```mermaid
flowchart LR
  client([Client]):::edge
  subgraph runtime["Docker Compose / Kubernetes namespace"]
    direction LR
    api["API · FastAPI + Uvicorn<br/>/ask /ingest /healthz /readyz /metrics<br/>rate limit · JSON logs"]:::app
    worker["Worker / Indexer<br/>one-shot job<br/>chunk → embed → upsert"]:::app
    emb["FastEmbed (CPU)<br/>bge-small-en-v1.5 · 384-d<br/>baked into image"]:::app
    mock["Mock answer provider<br/>deterministic template"]:::app
    pg[("PostgreSQL + pgvector<br/>documents · chunks · HNSW cosine")]:::data
    docs[/"data/docs/*.md"/]:::data
    prom["Prometheus<br/>scrape + alert rules"]:::obs
    graf["Grafana<br/>provisioned dashboard"]:::obs
  end
  client -->|"HTTP"| api
  api --> emb
  api -->|"similarity search"| pg
  api --> mock
  docs --> worker
  worker --> emb
  worker -->|"upsert chunks + vectors"| pg
  api -. "POST /ingest runs the same indexing module" .-> worker
  prom -->|"scrape /metrics"| api
  graf -->|"query"| prom
  waf["WAF / TLS / API auth<br/>PROPOSED, not deployed"]:::red -. "in front of" .-> api

  classDef app fill:#5B6B7F,stroke:#3F4B5A,color:#ffffff
  classDef data fill:#7A8F8C,stroke:#566866,color:#ffffff
  classDef obs fill:#D8CBA8,stroke:#9C906F,color:#222222
  classDef edge fill:#ffffff,stroke:#5B6B7F,color:#222222
  classDef red fill:#B3706A,stroke:#7F4D49,color:#ffffff
```

## 2. Services and responsibilities

| Component | Responsibility | Where |
|---|---|---|
| API | HTTP contract, validation, rate limiting, request IDs, metrics, orchestration of retrieval + answer | `api/app/` (routes → services → database) |
| `services/embedding.py` | FastEmbed wrapper; passage vs query embedding; dimension check | |
| `services/rag.py` | embed query → pgvector search → threshold → answer provider → timings | |
| `services/answer_provider.py` | **mock** provider (labelled), interface for a real one | |
| `database/` | pooled psycopg3 connections, schema, SQL (bound parameters only) | |
| Worker / indexer | discover `.md`, stable doc IDs, chunk, embed, idempotent upsert, delete removed docs | `worker/` (also imported by `POST /ingest`) |
| PostgreSQL + pgvector | the only datastore: documents, chunks, vectors (HNSW, cosine) | one instance, no separate vector DB, no Redis |
| Prometheus | scrapes the API, evaluates `observability/prometheus/alerts.yml` | Compose only |
| Grafana | dashboard `observability/grafana/dashboards/jenie-helpdesk.json` | Compose only |

The worker is deliberately a **one-shot job** (Compose `restart: "no"`, Helm `post-install/post-upgrade`
hook), not a service that pretends to be healthy.

## 3. `/ask` request flow

```mermaid
sequenceDiagram
  autonumber
  participant C as Client
  participant A as API
  participant E as FastEmbed
  participant P as PostgreSQL + pgvector
  participant M as Mock provider
  C->>A: POST /ask {query}
  A->>A: validate (1..1000 chars), rate limit (429 if exceeded), assign request_id
  A->>E: embed query (query_embed)
  E-->>A: 384-d vector
  A->>P: ORDER BY embedding <=> $1 LIMIT top_k
  P-->>A: chunks + cosine scores
  A->>A: drop scores < MIN_SCORE, group by document
  A->>M: question + retrieved context
  M-->>A: labelled MOCK answer
  A-->>C: 200 {answer, sources[title, score], latency_ms, provider:"mock"}
  Note over A,P: DB unavailable -> 503 within ~3 s (pool timeouts). Metrics: retrieval and provider durations, estimated tokens
```

## 4. Ingestion flow

```mermaid
flowchart TD
  start([docker compose up / POST /ingest / Helm hook]):::edge --> find["discover data/docs/**/*.md"]:::app
  find --> hash{"content hash<br/>changed?"}:::app
  hash -- "no" --> skip["unchanged: skip"]:::data
  hash -- "yes / new" --> read["read UTF-8; empty or unreadable → counted failure, continue"]:::app
  read --> chunk["chunk (800 chars, 100 overlap)"]:::app
  chunk --> embed["embed passages (FastEmbed)"]:::app
  embed --> upsert["transaction: replace the document's chunks + vectors"]:::data
  find --> gone["documents whose file disappeared → delete (cascade)"]:::data
  upsert --> report["report: files found / indexed / unchanged / skipped, chunks, failures"]:::obs
  skip --> report
  gone --> report
  classDef app fill:#5B6B7F,stroke:#3F4B5A,color:#ffffff
  classDef data fill:#7A8F8C,stroke:#566866,color:#ffffff
  classDef obs fill:#D8CBA8,stroke:#9C906F,color:#222222
  classDef edge fill:#ffffff,stroke:#5B6B7F,color:#222222
```

Re-ingestion is idempotent (verified: a second run reports `files_indexed: 0, files_unchanged: 12`).
A document ID is derived from its path, so renaming a file removes the old entry and creates a new one.

## 5. Deployment flow

```mermaid
flowchart LR
  pr(["push / PR"]):::edge --> ci
  subgraph ci["ci.yml (read-only token)"]
    direction TB
    l["ruff + pytest"]:::obs --> h["helm lint/template dev+prod"]:::obs --> b["build api+worker"]:::obs --> t["Trivy: image · fs · chart"]:::obs --> s["secret scan · actionlint"]:::obs
  end
  ci --> dispatch(["manual: deploy.yml"]):::edge
  dispatch --> pub["publish images :git-SHA"]:::app --> dev["deploy dev<br/>helm upgrade --rollback-on-failure<br/>+ helm test"]:::app
  dev -- "smoke test fails" --> rb1["helm rollback"]:::red
  dev --> gate{"protected environment<br/>'prod' (GitHub setting)"}:::red
  gate --> prod["deploy prod<br/>+ helm test"]:::app
  prod -- "smoke test fails" --> rb2["helm rollback"]:::red
  classDef app fill:#5B6B7F,stroke:#3F4B5A,color:#ffffff
  classDef obs fill:#D8CBA8,stroke:#9C906F,color:#222222
  classDef edge fill:#ffffff,stroke:#5B6B7F,color:#222222
  classDef red fill:#B3706A,stroke:#7F4D49,color:#ffffff
```

Status: the Helm logic (`scripts/helm-deploy.sh`) and every check in `ci.yml` were run locally against k3d.
`ci.yml` has run on GitHub (run #1 on commit 37caa83 passed all jobs, 1m57s). `deploy.yml` has **never run on GitHub**, there is no cluster reachable from GitHub, and
the `prod` environment is restricted to `main` but has no required reviewers, so there is no approval gate yet. Deployment is a rolling
update (`maxSurge 1`, `maxUnavailable 0`, readiness gating, `preStop` + 30 s grace) and is **not**
zero-downtime as measured (~1 s of dropped requests on k3d with NetworkPolicy).

## 6. Environment separation

| | Compose (demo) | k3d `dev` | `prod` values |
|---|---|---|---|
| Runtime | Docker Compose | namespace `jenie-dev` | namespace `jenie-prod` (installed on k3d for testing; a real prod cluster is not available) |
| API replicas | 1 | 1 | 2, HPA 2-4, PDB `minAvailable: 1`, anti-affinity |
| Database | Postgres container + volume | demo StatefulSet | demo StatefulSet; **managed PostgreSQL recommended** (`postgres.enabled=false`) |
| Ingress | none (localhost ports) | none (port-forward) | Ingress with a **path allowlist**, `trustForwardedFor` for the proxy |
| Secrets | `.env` | k8s Secret (created manually) | k8s Secret / external secret store (proposed) |
| Observability | Prometheus + Grafana | pods annotated for scraping; stack not deployed | same |

One chart, `values.yaml` + `values-dev.yaml` / `values-prod.yaml`. Isolation between environments is
by namespace + NetworkPolicy here; real production should use separate clusters/accounts.

## 7. Key choices and trade-offs

| Choice | Why | Trade-off |
|---|---|---|
| pgvector in the same PostgreSQL | one datastore to run, back up and secure; transactional with metadata | not specialised for very large vector sets; HNSW tuning is yours |
| FastEmbed on CPU, model baked into the image | no external API, reproducible, fast start (no download at runtime) | image ≈ 664 MB; model change = rebuild + re-index (schema enforces the dimension) |
| Mock answer provider behind an interface | no paid dependency, deterministic tests | answers are not natural language; quality cannot be judged end-to-end |
| In-process rate limiter | zero extra infrastructure | per pod, not global (measured ≈ N × limit); needs an edge/shared limiter at scale |
| Rolling update + readiness probes | simple, standard, demonstrable | not zero-downtime as measured; no canary/blue-green |
| Helm single chart + values files | no duplication across environments | in-chart Postgres is demo-only |
| Helm hook for the indexer Job | indexing runs after install/upgrade, idempotently | a failing hook fails (and rolls back) the release |
| Trivy gate on *fixable* HIGH/CRITICAL | actionable; unfixed CVEs are documented instead of blocking | 11 unfixed HIGH OS CVEs remain accepted and listed |
| GitHub Actions pinned by SHA, least privilege | supply-chain hygiene | manual bumps (Dependabot recommended, not configured) |
| Prometheus + Grafana, no Alertmanager | meets the requirement with minimal moving parts | alerts are visible but nobody is paged |
