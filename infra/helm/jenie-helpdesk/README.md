# jenie-helpdesk Helm chart

One chart, two environments (`values-dev.yaml`, `values-prod.yaml`) on top of `values.yaml`.
Tested with **Helm v4.2.3** on **k3d v5.9.0 / k3s v1.34.1** (see "Verified" and "Limitations").

| Resource | Notes |
|---|---|
| API `Deployment` + `Service` | RollingUpdate (`maxSurge 1`, `maxUnavailable 0`), liveness `/healthz`, readiness `/readyz`, startup probe, `preStop` sleep + 30s grace |
| Indexer `Job` | Helm `post-install,post-upgrade` hook; idempotent |
| PostgreSQL (pgvector) `StatefulSet` | **Demo only**: 1 replica, no backups. Disable with `postgres.enabled=false` |
| `ConfigMap` | non-secret settings; pods roll when it changes (checksum annotation) |
| Secret **reference** | chart never creates or stores secret values |
| `ServiceAccount` | no token mounted, no Role/RoleBinding (the app never calls the Kubernetes API) |
| `NetworkPolicy` x3 | api / indexer / postgres (see below) |
| `Ingress` (path allowlist), `HPA`, `PodDisruptionBudget` | enabled in prod values |
| `helm test` pod | post-deploy smoke test through the Service (`/readyz` + `/ask`) |

Security context on every pod: non-root, `readOnlyRootFilesystem`, all capabilities dropped,
`seccomp: RuntimeDefault`, no privilege escalation.

## Prerequisites
`docker`, `kubectl`, `helm` v4, `k3d` (local cluster). Images must exist in the cluster (below).

## 1. Local cluster (k3d)

```bash
# This host (Docker Desktop / WSL2) uses cgroup v1. k3s >= 1.35 refuses to start on cgroup v1,
# which k3d 5.9.0 uses by default, so pin an older k3s image:
k3d cluster create jenie --image rancher/k3s:v1.34.1-k3s1 --servers 1 --agents 0 \
  -p "127.0.0.1:8088:80@loadbalancer"

TAG=$(git rev-parse --short HEAD)
docker compose build api worker
docker tag jenie-helpdesk-api:local    jenie-helpdesk-api:$TAG
docker tag jenie-helpdesk-worker:local jenie-helpdesk-worker:$TAG
k3d image import jenie-helpdesk-api:$TAG jenie-helpdesk-worker:$TAG pgvector/pgvector:pg16 -c jenie
```

## 2. Secret (created by you, never by the chart)

```bash
kubectl create namespace jenie-dev
kubectl -n jenie-dev create secret generic jenie-helpdesk-secrets \
  --from-literal=POSTGRES_PASSWORD="$(openssl rand -hex 16)"   # URL-safe: it is embedded in DATABASE_URL
```
Real clusters: use a managed secret store (External Secrets Operator / Sealed Secrets / cloud
secret manager) to produce the same Kubernetes Secret.

## 3. Lint, render, install, test

```bash
C=infra/helm/jenie-helpdesk
for e in dev prod; do
  helm lint     $C -f $C/values-$e.yaml --set image.tag=$TAG
  helm template jenie-helpdesk $C -n jenie-$e -f $C/values-$e.yaml --set image.tag=$TAG >/dev/null
done

# Helm v4: --atomic was replaced by --rollback-on-failure (it also defaults --wait to "watcher")
helm upgrade --install jenie-helpdesk $C -n jenie-dev -f $C/values-dev.yaml \
  --set image.tag=$TAG --rollback-on-failure --timeout 5m

helm test jenie-helpdesk -n jenie-dev          # post-deploy smoke test
```
`image.tag` is mandatory (the chart refuses to render without it): use the git SHA, not `latest`.

## 4. Upgrade and rollback

```bash
helm upgrade jenie-helpdesk $C -n jenie-dev -f $C/values-dev.yaml --set image.tag=<new> --rollback-on-failure --timeout 5m
helm history  jenie-helpdesk -n jenie-dev
helm rollback jenie-helpdesk <revision> -n jenie-dev --wait --timeout 3m
```
* `--rollback-on-failure` rolls back automatically **only when the upgrade fails** (pods never become Ready, hook fails, timeout).
* If the upgrade "succeeds" but the app is wrong, nothing rolls back by itself: run `helm test`, and on failure `helm rollback` (demonstrated below).

## 5. External (managed) database instead of the demo StatefulSet

```bash
helm upgrade --install ... --set postgres.enabled=false --set networkPolicy.externalDatabaseCidr=10.0.0.0/24
# Secret key DATABASE_URL must hold the full URL (renders and lints; NOT tested against a live external DB)
```

## Verified on k3d (what was actually run)

| Check | Result |
|---|---|
| `helm lint` / `helm template`, dev and prod | pass |
| Install dev (first try) | 45 s; api Ready, indexer Job `Complete` (12 files / 12 chunks), 0 restarts |
| Upgrade with no change | indexer re-ran: `files_unchanged: 12` (idempotent) |
| `helm test` | 6/6 pass after adding a connect retry (see limitations) |
| API started while DB was down | pod `Running`, `Ready=false`, **0 restarts**, `/healthz` 200 and `/readyz` 503; Ready ~9.4 s after Postgres came back |
| Upgrade to a non-existent image + `--rollback-on-failure --timeout 90s` | release revision 15 `failed`, automatically rolled back to revision 14 (new revision 16); old pod kept serving |
| Manual `helm rollback` | image reverted, new revision created |
| Upgrade that succeeds but breaks the app (`minScore=0.99`) | Helm reported success, `helm test` **failed**, explicit `helm rollback` fixed it, `helm test` passed |
| NetworkPolicy | other namespace -> API: refused; unlabelled pod -> Postgres: refused; API -> Postgres: ok; API -> 1.1.1.1:443: refused (control: a pod with no policy reached it, so the policy is what blocks) |
| Container hardening | uid 10001, `/` read-only, `CapEff=0`, `NoNewPrivs=1` |
| Prod values install | 21 s; 2 API pods, HPA, PDB, Ingress; reachable through traefik with a Host header |
| HPA | under load CPU hit 840% of request and it scaled 2 -> 4 replicas |
| Graceful shutdown (dev pod deleted while a request was in flight) | `/ask` held for ~11 s by a Postgres table lock, `kubectl delete pod`: the request **finished with HTTP 200 after the pod entered Terminating** (after preStop 5 s + SIGTERM), pod replaced, 0 restarts. The request was issued from inside the pod (`kubectl exec`), not through the Service |

## Limitations (honest list)

* **NOT zero-downtime as tested.** During rolling updates with in-cluster traffic (~15-20 req/s),
  NetworkPolicy enabled: **9 of 11 rollouts dropped 4-6 requests (~1 s window)** out of ~700-1200
  (dev 1 replica and prod 2 replicas). With NetworkPolicy disabled: 0 of 2 rollouts dropped any.
  Delaying readiness by 6 s did not help. Likely cause: the cluster's NetworkPolicy controller
  rejecting connections briefly while pod churn is processed, but that is **not proven**. Other CNIs
  may behave differently. Clients should retry.
* **Not highly available.** One PostgreSQL pod (no replication/backups), single-node test cluster.
  Two API replicas + PDB were installed, but node-failure behaviour was not tested.
* **Graceful shutdown has a hard bound:** uvicorn waits 20 s for in-flight requests after SIGTERM, then cancels them (client gets HTTP 500, measured 21.3 s). A request needing longer is cut. Requests that finished within the window completed normally (above). Kubernetes: 5 s preStop + 20 s = 25 s < 30 s grace period.
* New pods' first connections can be refused for ~1 s (hence the retry in the smoke test and the
  DB-connect retry in the indexer).
* The Ingress routes only the paths in `ingress.paths` (`/ask`, `/healthz`, `/docs`, `/openapi.json`); `/metrics` and `/ingest` are not exposed (verified through traefik: 404). `/ask` has no authentication and `/docs` is public in the demo; see `SECURITY.md`.
* Rate limiting is **per pod** (`config.rateLimit.*`): with 2 replicas one client got 119 of 250 rapid requests through (≈ 2 × 60). See `SECURITY.md`.
* Prometheus/Grafana are not deployed by this chart (they are part of the Compose demo only).
  The pods carry `prometheus.io/*` annotations for an annotation-based Prometheus.
* A failing indexer hook fails the release (and triggers a rollback with `--rollback-on-failure`).
* Not tested: TLS, an external database, multi-node scheduling, `helm upgrade` from older chart versions.
* Image digests/signing are not enforced; tags are immutable only by convention.

## Cleanup
```bash
helm uninstall jenie-helpdesk -n jenie-dev; kubectl delete ns jenie-dev jenie-prod   # PVCs go with the namespace
k3d cluster delete jenie
```
