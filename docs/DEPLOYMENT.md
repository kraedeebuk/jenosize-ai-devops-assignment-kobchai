# CI/CD and deployment

## What exists

| File | Purpose | Status |
|---|---|---|
| `.github/workflows/ci.yml` | ruff, pytest (with a pgvector service), Helm lint/template for dev+prod, build api+worker images, Trivy (image, filesystem, Helm chart), secret scan, actionlint | Written and linted with `actionlint`. **Run #1 on commit 37caa83 passed all jobs on GitHub (1m57s).** Every check it runs was also run locally in an equivalent form (see below). |
| `.github/workflows/deploy.yml` | Manual (`workflow_dispatch`) deploy: CI gate → publish images tagged with the commit SHA → deploy **dev** → smoke test → **approval** → deploy **prod** → smoke test | Written and linted; **not executed on GitHub**. |
| `scripts/helm-deploy.sh` | The deploy + smoke test + rollback logic used by the workflow | **Run for real against a local k3d cluster** (4 scenarios, below). |
| `scripts/secret-scan.sh`, `scripts/trivy-local.sh` | Local equivalents of the CI scans (Docker only) | Run for real. |

## What it does NOT do

* **It does not deploy to a local k3d cluster.** GitHub-hosted runners cannot reach a developer's
  machine. For local use run the Helm commands from `infra/helm/jenie-helpdesk/README.md` or
  `IMAGE_TAG=<tag> scripts/helm-deploy.sh dev` yourself.
* It cannot deploy anywhere until you provide a **reachable cluster** and the GitHub settings below.
  `deploy-dev` is skipped unless the repository variable `DEPLOY_ENABLED` is `true`.
* The approval gate before prod is a **GitHub setting**, not code.

## GitHub setup required for deploy.yml

1. Settings → Environments → create **`dev`** and **`prod`**.
   * `prod`: enable **Required reviewers** (and restrict to the `main` branch). This is what stops an
     unreviewed prod deploy. Verify it before trusting it.
2. Environment secrets: `KUBE_CONFIG` in each environment (separate credentials per environment;
   namespace-scoped, short-lived if possible — see `SECURITY.md`).
3. Repository variables: `DEPLOY_ENABLED=true`; optional `DEPLOY_RUNNER` (label of a self-hosted
   runner that can reach the cluster; default `ubuntu-latest`), `PULL_SECRET` (name of an
   imagePullSecret for GHCR if the images are private), `PROD_INGRESS_HOST`.
4. In each cluster namespace, create the application Secret **before** the first deploy:
   `kubectl -n jenie-<env> create secret generic jenie-helpdesk-secrets --from-literal=POSTGRES_PASSWORD=...`
   (and the pull secret if needed). The workflow never handles application secrets.
5. Self-hosted runner path (cluster on a private network): register a runner inside that network,
   give it `helm` v4 and `kubectl`, and set `DEPLOY_RUNNER` to its label.

## Image tags

Images are built once per commit and tagged `ghcr.io/<owner>/jenie-helpdesk-{api,worker}:<full git SHA>`.
The chart refuses to render without `image.tag`, and `helm-deploy.sh` refuses `latest`. A tag is
immutable only by convention (registries allow overwriting); deploying by digest and signing images
are recommendations, not implemented.

## Rollback — what is automatic and what is not

| Situation | What happens | Tested on k3d |
|---|---|---|
| Upgrade fails (pods never Ready, e.g. bad image; indexer hook fails; timeout) | `helm upgrade --rollback-on-failure` reverts to the previous revision by itself | yes: non-existent tag → rolled back, exit 1 |
| Upgrade succeeds but the app is wrong (smoke test `helm test` fails) | Helm does **not** roll back. `helm-deploy.sh` runs `helm rollback <previous revision>` and exits 1 | yes: `minScore=0.99` → smoke test failed → script rolled back, config restored, `helm test` passes again |
| First install fails its smoke test | nothing to roll back to; the script fails | not tested |
| Manual | `helm history jenie-helpdesk -n <ns>` then `helm rollback jenie-helpdesk <rev> -n <ns> --wait` | yes (Phase 4) |

Helm v4 note: `--atomic` no longer exists; the flag is `--rollback-on-failure`.

Graceful shutdown (tested): after SIGTERM uvicorn refuses new connections and lets in-flight requests finish for up to 20 s (Kubernetes: 5 s `preStop` + 20 s inside a 30 s grace period; Compose: `stop_grace_period: 30s`).

Do not read this as zero-downtime: rolling updates were measured dropping a few requests (about 1 s)
on k3d with NetworkPolicy enabled; see `infra/helm/jenie-helpdesk/README.md`.

## Local equivalents of the CI jobs

```bash
pip install -r requirements-dev.txt && ruff check . && ruff format --check . && pytest -q -m "not slow"
# DB-backed tests: TEST_DATABASE_URL=postgresql://... (a pgvector Postgres) pytest -q -m "not slow"
helm lint infra/helm/jenie-helpdesk -f infra/helm/jenie-helpdesk/values-prod.yaml --set image.tag=x
docker compose build api worker && scripts/trivy-local.sh
scripts/secret-scan.sh
docker run --rm -v "$PWD:/repo" -w /repo rhysd/actionlint:1.7.12
```
