# Coverage against the Jenosize assignment brief

Checked item by item against the brief ("Test Assignment - AI DevOps Engineer"). Evidence is
something that was actually run unless the row says otherwise. Last full re-run: 2026-11-15 (SLO row updated after the SLO work).

Legend: ✅ done and verified · 🟡 partly, or verified only locally / by linting · ❌ not done

## Submission requirements

| Requirement | Status | Note |
|---|---|---|
| GitHub repo | 🟡 | Repository prepared locally with a single commit and `origin` set to `https://github.com/kraedeebuk/jenosize-ai-devops-assignment-kobchai.git`. `ci.yml` run #1 on commit 37caa83 **passed on GitHub** (1m57s); `deploy.yml` has **never run on GitHub** |
| README | ✅ | `README.md` |
| Architecture diagram | ✅ | `ARCHITECTURE.md`: 4 Mermaid blocks render with mermaid-cli (syntax checked locally; **not yet viewed on GitHub**) |
| Deployed demo URL **or** local docker-compose | ✅ (B) | docker-compose path verified from a fresh clone; **no deployed URL** (option A not done) |
| Language: English | ✅ | All documents, scripts and code comments are English. The Thai per-phase study notes were removed from this repository (checked: no Thai characters in tracked text files) |
| Repo name `jenosize-ai-devops-assignment-[yourname]` | ✅ | Folder and `origin` URL use `jenosize-ai-devops-assignment-kobchai`; the GitHub repository itself has not been pushed to |

## Tasks

| # | Requirement | Status | Evidence / gap |
|---|---|---|---|
| 1 | IaC: Terraform **or** k8s manifests/Helm | ✅ | Helm chart `infra/helm/jenie-helpdesk`; lint + template pass for dev and prod; installed on k3d |
| 1 | Separate dev and prod environments | ✅ | `values-dev.yaml` / `values-prod.yaml`, namespaces `jenie-dev`/`jenie-prod` (both installed on a local k3d; no real prod cluster) |
| 1 | Network/security baseline | ✅ | namespaces, NetworkPolicy (behaviour tested: cross-namespace, DB isolation, egress), non-root/read-only/caps dropped, PSA `restricted` dry-run |
| 1 | Least-privilege IAM | 🟡 | Kubernetes side done (dedicated ServiceAccount, no token, no RBAC needed). **Cloud IAM does not exist** (no cloud account); IRSA / scoped OIDC roles are described in README §12 only |
| 1 | Secrets management strategy | 🟡 | Strategy documented (k8s Secret now; Secrets Manager + External Secrets proposed). SOPS / Sealed Secrets / ESO are **not implemented** |
| 1 | DR / backups outline | ✅ | SECURITY.md §4 + README §11; backup/restore tested (counts + similarity search). No automation, PITR or drills |
| 1 | `/infra` folder + README section | ✅ | `infra/helm/...`, chart README, README §9/§12 |
| 2 | CI: lint + unit tests | 🟡 | `ci.yml` runs ruff + pytest with a pgvector service. Run #1 on commit 37caa83 passed on GitHub (1m57s); same commands pass locally |
| 2 | Build Docker images | 🟡 | `ci.yml` matrix build. Images build locally; the CI build job passed in run #1 on GitHub |
| 2 | Security scanning (Trivy) | 🟡 | Trivy fs/chart/image in `ci.yml` (SHA-pinned action); run for real locally via `scripts/trivy-local.sh`: 0 fixable HIGH/CRITICAL, 11 unfixed HIGH OS CVEs documented |
| 2 | Deploy to env or simulate in local k8s | 🟡 | `deploy.yml` (dev → protected prod) written and linted; deploy logic (`scripts/helm-deploy.sh`) run on k3d in 4 scenarios. `deploy.yml` never run; `prod` environment is restricted to `main` but has no required reviewers (no approval gate); no cluster reachable from GitHub |
| 2 | Versioned artifacts / tagging strategy | 🟡 | git-SHA tags published by `deploy.yml` (not run). Semver is a documented policy; **not automated** |
| 2 | `.github/workflows/*` + short explanation | ✅ | `docs/DEPLOYMENT.md`, README §8-§9 |
| 3 | One of Blue/Green, Canary, Rolling | ✅ | Rolling (`maxSurge 1`, `maxUnavailable 0`) |
| 3 | Health checks, healthz, probes | ✅ | `/healthz`, `/readyz`, liveness/readiness/startup probes; API-start-while-DB-down tested |
| 3 | Automatic rollback conditions | ✅ | `--rollback-on-failure` on failed upgrades; explicit rollback after failed smoke test; both tested on k3d |
| 3 | Graceful shutdown | ✅ (with a bound) | Tested on Compose (`scripts/test-graceful-shutdown.sh`, 8 s request held by a DB lock: HTTP 200, new request refused, exit 0; a 25 s request fails as expected) and on k3d (pod deleted mid-request: 200 after SIGTERM, 0 restarts). Requests beyond uvicorn's 20 s window are cut (HTTP 500). Rolling updates are still **not zero-downtime** (~1 s of dropped requests on k3d) |
| 4 | Structured JSON logs | ✅ | JSON with request ID, service, level, route; verified in container logs |
| 4 | Metrics: requests, errors, p95, retrieval/answer time, cost proxy | ✅ | `jenie_*` series; p95 via `histogram_quantile`; tokens are **estimates** (chars/4) |
| 4 | Dashboard (JSON export or screenshots) | ✅ | `observability/grafana/dashboards/jenie-helpdesk.json` (16 panels, provisioned and loaded) plus 4 screenshots in `docs/screenshots/` (normal; DB down with alerts firing in Grafana and in Prometheus; recovered), described in README §6. The screenshot contents were checked by the repo owner; the assistant that wrote this text did not inspect the images. The red horizontal line on the 5xx and p95 panels is the alert threshold (verified in the dashboard JSON) |
| 4 | ≥ 2 alert rules | ✅ | 4 rules, `promtool test rules` passes; **no Alertmanager**, so nothing is notified |
| 4 | "Dashboard tied to SLOs" (rubric) | 🟡 | `docs/SLO.md` defines availability (99.5 %) and `/ask` latency (95 % ≤ 1 s) SLOs, error budget, and maps each alert to them; two burn-rate alerts added and covered by promtool tests (incl. broken-rule mutations) and a live outage run; dashboard has SLI + burn-rate panels. Gaps: targets are proposals not derived from real traffic, no 30-day data (7-day retention), no Alertmanager, new panels not inspected visually |
| 4 | Tracing (optional) | ❌ | No OpenTelemetry/tracing |
| 5 | No secrets in repo | ✅ | `.env` ignored; `scripts/secret-scan.sh` (gitleaks + Trivy) PASS, positive-control tested |
| 5 | Dependency scan in CI | 🟡 | In `ci.yml` (run #1 on commit 37caa83 passed on GitHub); also run locally |
| 5 | Minimal permissions / RBAC | ✅ | workflow `contents: read`, per-job grants; SA without token; container hardening |
| 5 | Rate limiting | ✅ | in-process, per pod; behaviour measured (≈ N × limit) |
| 5 | WAF idea (outline ok) | ✅ | proposal in SECURITY.md; **not deployed** |
| 5 | SECURITY.md with approach + threat assumptions | ✅ | |
| 6 | 10-20 markdown docs | ✅ | 12 original documents in `data/docs/` |
| 6 | Worker indexes into the vector store | ✅ | pgvector; idempotent re-ingestion verified |
| 6 | `POST /ask` answer + sources | ✅ | |
| 6 | Eval script, 5 queries, pass/fail/latency | ✅ | `scripts/eval.py`: 9 queries, 9/9 pass, negative controls fail correctly. Tiny corpus, not a benchmark |
| 7 | Option A deployed URL | ❌ | none |
| 7 | Option B docker-compose launching everything | ✅ | verified from a fresh clone |
| 7 | README: run locally, deploy, env vars, test /ask, dashboards | ✅ | README §2-§9, §7 |

## Minimum endpoint specs

| Spec | Status | Note |
|---|---|---|
| `GET /healthz` → ok | ✅ | returns `{"status":"ok"}` |
| `POST /ingest` | ✅ | returns counts (files/chunks/failures); plus a one-shot worker |
| `POST /ask` → `{answer, sources[{title, score}], latency_ms}` | ✅ | one **extra** field `provider` (always `"mock"`) so mock output is never mistaken for an LLM |

## Suggested repo structure

| Expected | Actual | Status |
|---|---|---|
| `/api` (Dockerfile, `app/`) | same | ✅ |
| `/worker` (Dockerfile, `indexer/`) | `worker/indexer.py` (a module, not a directory) | 🟡 cosmetic difference |
| `/infra` (terraform/ or k8s/helm/) | `infra/helm/jenie-helpdesk` | ✅ |
| `/observability` (grafana dashboards, alert rules) | `observability/{grafana,prometheus}` | ✅ |
| `/data`, `/scripts` (eval) | `data/docs`, `scripts/eval.py` (+ smoke-test, helm-deploy, scans) | ✅ |
| `docker-compose.yml`, `README.md`, `SECURITY.md` | present | ✅ |

## Evaluation rubric (self-assessment, not a score)

| Area (weight) | Strengths | Weaknesses to be aware of |
|---|---|---|
| IaC & environments (20%) | one chart, dev/prod values, NetworkPolicy tested, scaling story written, HPA tested | no Terraform/cloud modules; prod not on a real cluster; DB is a single demo pod |
| CI/CD (20%) | scans, SHA-pinned actions, least privilege, tested deploy+rollback script | **`deploy.yml` never ran on GitHub**; no approval gate (no required reviewers on `prod`); no semver release automation; no real deploy target |
| Observability (20%) | JSON logs, histogram p95, alert tests, dashboard, SLO document with burn-rate alerts | no Alertmanager, SLO targets are proposals (no real traffic, 7-day retention), no tracing |
| Security (15%) | secret scanning, hardening, rate limit, Trivy findings reviewed | no auth, no TLS, WAF not deployed, 11 unfixed HIGH OS CVEs, no lock file with hashes |
| AI workload readiness (15%) | RAG pipeline, pgvector, eval script, latency and token-proxy metrics | mock LLM; tiny corpus; 9-query check; no caching; provider switch exists but only `mock` is implemented |
| Documentation (10%) | README with real outputs, screenshots and limitations, ARCHITECTURE, SECURITY, SLO | README sections not re-run from a fresh clone of this final repository for k3d/GitHub |

## Bonus

| Item | Status |
|---|---|
| Autoscaling policy (HPA) | ✅ configured for prod; observed scaling 2 → 4 replicas under CPU load on k3d |
| Cost optimization notes | 🟡 written (README §13) as reasoning; no measurements beyond image size and latency |
| OpenTelemetry end-to-end tracing | ❌ |
| DR runbook + backup/restore test | 🟡 restore tested twice (counts and similarity search); the "runbook" is a README/SECURITY section, not a drill-tested runbook |
| Feature flag for model/provider switch | 🟡 `LLM_PROVIDER` env (default `mock`), unknown value fails startup (verified in the container and in `helm lint`), env/Compose/Helm wired, unit + endpoint tests with a test-only stand-in. **No real provider exists** (deliberately: no API keys), so it switches between one option |

## "What a strong submission feels like" checklist

1. `docker compose up` → ✅ (fresh clone)  2. ingest docs → ✅  3. `/ask` shows sources → ✅
4. Grafana shows latency and errors → ✅ (screenshots in README §6: normal, incident, recovered)
5. CI passing + scanning + deploy flow → ❌ **cannot be shown: nothing has run on GitHub**; only local equivalents
6. Scaling story for real clients → ✅ README §12-§14 (text only)

## Known weak points (summary)

Not zero-downtime · no HA/DR · no auth/TLS · no Alertmanager · SLOs only proposed (no real traffic) · no tracing · per-pod rate
limit · `deploy.yml` never run on GitHub · no deployed URL ·
11 unfixed HIGH OS CVEs · not tested: external DB, multi-node, TLS, the
AWS outline.
