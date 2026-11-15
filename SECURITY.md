# Security

This is a **demonstration** system, not a hardened production service. This document separates
what is **implemented and was verified** from what is only **recommended**. If something is not
listed under "Implemented", assume it is not there.

Legend: ✅ implemented and verified (how it was verified is noted) · ⚠️ partial / known gap · 📝 recommendation only (not built)

## 1. Assets and trust boundaries

| Asset | Where | Sensitivity |
|---|---|---|
| Knowledge-base documents and their embeddings | PostgreSQL (`documents`, `chunks`) | Low in this demo (sample docs); real helpdesk content could be sensitive |
| Database credentials | `.env` (Compose) / Kubernetes Secret `jenie-helpdesk-secrets` | High |
| User questions | in flight to `/ask` only; **not stored, not logged** | Potentially sensitive |
| Container images / CI credentials | GHCR, GitHub environment secrets (`KUBE_CONFIG`) | High (supply chain) |

```
Internet / client ──► [Ingress]* ──► API pods ──► PostgreSQL
                         │              │  └──► (embedding model baked into the image; no outbound calls)
                         │              └──► /metrics ◄── Prometheus (inside the cluster / Compose network)
   * only /ask, /healthz, /docs, /openapi.json are routed. /metrics and /ingest are not.
Boundaries: client↔ingress (untrusted), ingress↔API (semi-trusted), API↔DB (trusted, NetworkPolicy-restricted),
CI runner↔cluster (privileged: holds a kubeconfig).
```

## 2. Threat assumptions

In scope: unauthenticated internet clients abusing the public endpoints (scraping, flooding, malformed
input); a compromised application container trying to reach the database or the internet; leaked
secrets in git; vulnerable dependencies / base images; a bad deploy.

Out of scope / not defended: a compromised cluster node or admin; a malicious insider with cluster-admin;
denial of service beyond simple per-client throttling; prompt-injection or data-exfiltration through
the answer provider (there is no real LLM: the provider is a deterministic **mock**); regulatory
compliance (GDPR etc.).

## 3. Controls

### 3.1 Secrets

| | Status | Detail / verification |
|---|---|---|
| No secrets in git | ✅ | `.env` and `.env.*` are git-ignored; only `.env.example` (placeholders `CHANGE_ME`) is tracked. `scripts/secret-scan.sh` (gitleaks over all 7 commits + the working tree, plus Trivy secret scanner) passes; a **positive control** (fake GitHub token + tracked `.env`) made it fail as expected. Same script runs in CI. |
| Required env validated | ✅ | `DATABASE_URL` has no default, so the API/worker fail fast; Compose refuses to start without `POSTGRES_PASSWORD` / `GRAFANA_ADMIN_PASSWORD` (`:?`); chunk settings are range-checked. |
| Kubernetes | ✅ | The chart never creates or stores secret values; it only *references* an existing Secret (`secrets.existingSecret`). Rendered manifests were grepped for literals. |
| Logs | ✅ | JSON logs never include query text; keys such as `password`, `token`, `authorization`, `query` are redacted if passed (unit-tested). |
| Managed secret store | 📝 | In a real cloud use External Secrets Operator / Secrets Store CSI with AWS Secrets Manager, GCP Secret Manager, Azure Key Vault or Vault, to create the same Kubernetes Secret. Add rotation and short-lived DB credentials. Kubernetes Secrets are only base64 unless etcd encryption at rest is enabled (not verified on k3d). |
| Password in URL | ⚠️ | The pod builds `DATABASE_URL` from `$(POSTGRES_PASSWORD)`, so the password must be URL-safe (`openssl rand -hex 16` is). |

### 3.2 Network exposure

| | Status | Detail / verification |
|---|---|---|
| Compose: host exposure | ✅ | API, Prometheus, Grafana bind `127.0.0.1` only; PostgreSQL publishes **no** port (verified: nothing listening on 5432 on the host). |
| Kubernetes: services | ✅ | Everything is `ClusterIP`; PostgreSQL is a headless ClusterIP service, never exposed. |
| NetworkPolicy | ✅ | Tested on k3d (k3s's controller enforces them): another namespace cannot reach the API; an unlabelled pod in the same namespace **cannot** reach PostgreSQL; the API can reach PostgreSQL but **not** the internet (control: a pod without a policy could). Enforcement depends on the CNI; some CNIs ignore NetworkPolicy. |
| Ingress allowlist | ✅ | The Ingress routes only `/ask`, `/healthz`, `/docs`, `/openapi.json` (`ingress.paths`). Verified through traefik on k3d: `/metrics` → 404, `/ingest` → 404, `/readyz` → 404. |
| **`/metrics` via Ingress** | ✅ (fixed) | Earlier in Phase 4 the Ingress routed `/` (everything), which **exposed `/metrics`**; that was documented as a limitation and is now fixed by the path allowlist. `/metrics` stays reachable inside the cluster/Compose network for Prometheus. It is unauthenticated on that internal network; NetworkPolicy allows same-namespace pods, so any pod in the namespace can read it. |
| API authentication | ⚠️ | **`/ask` and `/ingest` have no authentication.** `/ingest` is not routed by the Ingress and is rate-limited (5/min), but anything that can reach the Service (same namespace, or `kubectl port-forward`) can trigger a re-index. 📝 Add authentication (OIDC / API keys / mTLS) at an API gateway or in the app before real use. |
| TLS | ⚠️ | No TLS is configured (`ingress.tls: []`, host `helpdesk.example.com` is a placeholder). 📝 cert-manager + a real issuer. In-cluster traffic is plain HTTP. |
| `/docs` exposed | ⚠️ | Swagger UI is routed for the demo. 📝 Remove `/docs` and `/openapi.json` from `ingress.paths` in production. |
| WAF / edge protection | 📝 **proposal only — nothing is deployed** | A production setup would put a managed WAF (cloud WAF, or ModSecurity/Coraza with the OWASP Core Rule Set) in front of the Ingress for: global rate limiting and bot control, request-size limits, known-attack signatures, geo/IP rules, and TLS termination. None of this exists in this repository and none of it was tested. |

### 3.3 Container security

| | Status | Detail / verification |
|---|---|---|
| Non-root | ✅ | API/worker run as uid 10001 (verified in the running pod). PostgreSQL runs as uid 999 (needed: `initdb` requires a uid with a passwd entry). |
| Read-only root FS, no caps | ✅ | `readOnlyRootFilesystem`, `capabilities: drop [ALL]`, `allowPrivilegeEscalation: false`, seccomp `RuntimeDefault` on every pod. Verified in-pod: `touch /x` fails, `CapEff=0`, `NoNewPrivs=1`. Pod Security Admission `restricted` **dry-run** on both namespaces produced no warnings. In Compose the API and worker use the same read-only / cap-drop / no-new-privileges settings (PostgreSQL, Prometheus and Grafana containers are not hardened that way). |
| Minimal image | ✅/⚠️ | `python:3.12-slim`, multi-stage (build tools and caches stay out), pip/setuptools/wheel **removed** from the runtime image, `.dockerignore`, no extra packages installed (only `apt-get upgrade` of existing ones). It is still a full Debian userland (~660 MB mainly onnxruntime + model). 📝 Distroless/Chainguard images, base pinned by digest, image signing (cosign) and SBOM attestation. |
| ServiceAccount token | ✅ | `automountServiceAccountToken: false` everywhere. |
| Resource limits | ✅ | Requests/limits on every container (also a basic DoS guard). |
| Admission policy | 📝 | Enforce PSA `restricted` (label the namespaces) or Kyverno/Gatekeeper; not enabled in this repo. |

### 3.4 Dependency and image scanning

Trivy **0.76.2**, run for real on 2026-11-15. Locally with `scripts/trivy-local.sh` (Docker image
`aquasec/trivy`), and in CI via `aquasecurity/trivy-action` (`.github/workflows/ci.yml`; **CI run #1 on commit 37caa83
passed on GitHub, 1m57s**). Gate: fail on HIGH/CRITICAL that **have a fix**.

| Scan | Result |
|---|---|
| Filesystem: `requirements.txt` (7 direct pins), secrets, Dockerfiles | 0 HIGH/CRITICAL. Only `DS-0026 (LOW)`: no HEALTHCHECK on the **worker** image — intentional, it is a run-to-completion job. |
| Helm chart (dev and prod values) | 0 HIGH/CRITICAL. 6 LOW/MEDIUM, reviewed: `KSV-0110` default namespace (artifact of rendering without a namespace); `KSV-01010` flags keys `CHUNK_SIZE`, `LOG_LEVEL`… as "sensitive" (**false positive**); `KSV-0020/0021` PostgreSQL uid/gid 999 (required, see above); `KSV-0125` untrusted registry (`pgvector/pgvector` from Docker Hub — 📝 mirror/pin by digest). |
| Images, **before** fixes | 49 HIGH OS findings (47 after patching); **12 Python findings, all `pip` itself** (5 distinct MEDIUM + 1 distinct LOW CVE, each reported twice because the image carried two copies of pip: the venv's and the system's). |
| Images, **after** fixes | **0 HIGH/CRITICAL with a fix; 0 Python findings.** Fixes made: `apt-get upgrade` at build (picked up the fixed `zlib1g`, CVE-2026-76844/85091) and removing pip from the runtime image. Both images pass the gate (exit 0). |
| Still present | **11 unique HIGH CVEs with no upstream fix** in Debian 13.7 (below). Not gated (`--ignore-unfixed`) but **not resolved**. |

Unfixed HIGH CVEs (Debian 13.7 "trixie" base, same in API and worker): `CVE-2025-69720` (ncurses),
`CVE-2026-119373/119374/119379` (sqlite3), `CVE-2026-16742` (systemd libs), `CVE-2026-54369` (libacl),
`CVE-2026-76642/78408/78409/78410` (util-linux family: bsdutils, mount, libblkid, login, …),
`CVE-2026-9538` (perl-base). Most are in packages the application never invokes, but they cannot be
removed because they are essential to Debian. 📝 Re-scan on every build (CI does), rebuild when
Debian ships fixes, and consider a distroless base. Image and dependency pins are exact
(`==`), but transitive dependencies are not locked (no lock file / hashes) and the base image is a
moving tag.

Also 📝: enable Dependabot/Renovate for the pip pins, the base image and the pinned actions.

### 3.5 RBAC / least privilege

| | Status | Detail |
|---|---|---|
| Kubernetes | ✅ | The app never calls the Kubernetes API, so the chart creates a ServiceAccount with **no token and no Role/RoleBinding**. |
| CI | ✅ | Workflows default to `permissions: contents: read`; only the image-publish job gets `packages: write`. Third-party actions are pinned to commit SHAs (checked), CI uses `pull_request` (not `pull_request_target`) and uses no secrets. `actionlint` passes. |
| Deploy credential | ⚠️ | The deploy workflow needs a kubeconfig in an environment-scoped secret. 📝 Give it a **namespace-scoped** ServiceAccount/Role (Helm needs to manage Deployments, Jobs, Services, ConfigMaps, NetworkPolicies, StatefulSets, HPA/PDB/Ingress, Secrets *read*), not cluster-admin; prefer short-lived OIDC credentials over a static kubeconfig. |
| Protected `prod` environment | ⚠️ | `deploy.yml` targets `environment: prod`, but **the approval gate is a GitHub repository setting** (Settings → Environments → Required reviewers), not something in this repo. It has not been configured or tested here; verify it before relying on it. |

### 3.6 Rate limiting

✅ Implemented in the API (`api/app/ratelimit.py`): sliding window per client, `/ask` 60/min and
`/ingest` 5/min by default (`RATE_LIMIT_*`), `429` with `Retry-After`, counter
`jenie_rate_limited_total`, unit-tested. Health and metrics endpoints are not limited.

**Limitations — read before relying on it:**
* **Per process.** Counters live in each pod's memory. Measured on k3d through the Ingress with 2
  replicas: 250 rapid requests from one client → **119 accepted** (≈ 2 × 60) and 131 rejected. With N
  replicas (or an autoscaler) the real limit is about N × the setting; restarts reset it.
* **Client identity.** By default the key is the TCP peer address; behind an Ingress that would be
  the controller's IP, i.e. *all* clients share one bucket. The prod values therefore enable
  `trustForwardedFor`, which uses the **last** `X-Forwarded-For` entry. That is only safe with exactly
  one trusted proxy in front and the API unreachable except through it (same-namespace pods can
  still spoof it). A spoofed header did not bypass the limit through traefik (tested).
* It is a throttle, not DDoS protection. 📝 Enforce a global limit at the edge (Ingress/gateway/WAF)
  or share counters via Redis (not added: nothing else needs Redis).

### 3.7 Input validation

✅ `/ask` body validated by Pydantic (non-empty after trim, ≤ 1000 chars → `422`); the indexer only
reads `.md` files under the docs directory, skips empty files and files over 1 MB, and isolates
per-file failures. Queries are bound parameters (no string-built SQL).

## 4. Backup and restore (PostgreSQL)

The database holds only data that can be rebuilt from `data/docs` (re-run the indexer), so the real
recovery path for this demo is **re-ingest**. A backup matters once the documents are not in git.

**Tested** on the dev PostgreSQL in k3d (custom-format dump → restore into a scratch database →
compare): dump 33 KB; restored copy had **documents 12, chunks 12, chunks with embedding 12, 384-dim
vectors 12 — identical to the source**. A second test on the Docker Compose database (dump → restore
into a scratch database) then ran the **same pgvector similarity query with a real query embedding**
("How do I reset my password?") on both copies: the top-5 document titles and cosine scores were
**identical** (0.8017, 0.6714, 0.5607, 0.5546, 0.5481) and the HNSW index was recreated by the restore.
Not verified: large databases, `pg_dump` consistency under heavy writes, restoring over a live
system, or any restore drill beyond these two scratch-database tests.

```bash
# Kubernetes (dev). Backup:
kubectl -n jenie-dev exec jenie-helpdesk-postgres-0 -- sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > jenie.dump
# Restore into a fresh database (the pgvector extension must exist first):
kubectl -n jenie-dev exec jenie-helpdesk-postgres-0 -- sh -c 'createdb -U "$POSTGRES_USER" restore_test && psql -U "$POSTGRES_USER" -d restore_test -qc "CREATE EXTENSION IF NOT EXISTS vector"'
kubectl -n jenie-dev exec -i jenie-helpdesk-postgres-0 -- sh -c 'pg_restore -U "$POSTGRES_USER" -d restore_test --no-owner' < jenie.dump

# Docker Compose (same idea):
docker compose exec -T postgres sh -c 'pg_dump -U "$POSTGRES_USER" -d "$POSTGRES_DB" -Fc' > jenie.dump
```

Gaps (⚠️/📝): backups are **manual**; no schedule, retention, encryption or off-site copy; no
point-in-time recovery; the demo StatefulSet is a single replica on one PVC (losing the volume
loses the data). Production: use a managed PostgreSQL with automated backups + PITR (or a
`CronJob` that runs `pg_dump` to encrypted object storage), set RPO/RTO targets, and run restore
drills. Treat dump files as sensitive.

## 5. Summary: implemented vs recommended

| Implemented and verified | Recommended / not done |
|---|---|
| Secret hygiene + local and CI secret scanning (positive-control tested) | Managed secret store, rotation, etcd encryption |
| Non-root, read-only, caps dropped, seccomp, no SA token; PSA `restricted` dry-run clean | Admission policy enforcement, image signing/SBOM, distroless, digest pinning |
| NetworkPolicy (behaviour tested), ClusterIP-only, Ingress path allowlist (`/metrics`, `/ingest` unreachable) | TLS, API authentication, remove `/docs` in prod |
| In-process rate limiting (+ measured multi-replica behaviour) | Global rate limiting at the edge / Redis |
| Trivy fs/config/image: 0 fixable HIGH/CRITICAL; pip removed; OS patched at build | 11 unfixed HIGH Debian CVEs remain; lock file + hashes; Dependabot |
| Least-privilege workflow permissions, SHA-pinned actions, actionlint clean | Run on GitHub, configure protected `prod` environment, namespace-scoped deploy credential |
| Manual backup/restore tested | Automated, encrypted, off-site backups with PITR |
| — | **WAF: design proposal only, not deployed** |
