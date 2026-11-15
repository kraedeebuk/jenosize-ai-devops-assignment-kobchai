#!/usr/bin/env bash
# Deploy the chart to one environment, smoke-test it, and roll back if anything fails.
# Used by .github/workflows/deploy.yml; also runnable by hand against any cluster you can reach
# (this script was exercised against a local k3d cluster from a developer machine).
#
#   IMAGE_TAG=<git sha> scripts/helm-deploy.sh dev|prod
#
# Environment:
#   IMAGE_TAG        required. Immutable tag (git commit SHA). `latest` is refused.
#   REGISTRY_PREFIX  optional, e.g. "ghcr.io/acme/" (trailing slash). Empty = images by bare name.
#   PULL_SECRET      optional name of an imagePullSecret that already exists in the namespace.
#   INGRESS_HOST     optional, overrides ingress.host (prod values hold a placeholder).
#   RELEASE          default jenie-helpdesk
#   NAMESPACE        default jenie-<env>
#   HELM_TIMEOUT     default 5m
#   EXTRA_HELM_ARGS  optional extra `helm upgrade` flags (word-split), e.g. "--set config.topK=3"
#
# Rollback behaviour (Helm v4):
#   * `--rollback-on-failure` reverts automatically if the upgrade itself fails (pods never Ready,
#     indexer hook fails, timeout).
#   * If the upgrade "succeeds" but `helm test` (the smoke test) fails, Helm does NOT roll back;
#     this script does it explicitly to the revision that was live before.
#   * A first install has nothing to roll back to; the script then just fails.
# The Secret `jenie-helpdesk-secrets` must already exist in the namespace (see chart README).
set -euo pipefail

ENV_NAME="${1:?usage: helm-deploy.sh dev|prod}"
case "$ENV_NAME" in dev | prod) ;; *) echo "environment must be dev or prod" >&2; exit 2 ;; esac

: "${IMAGE_TAG:?IMAGE_TAG is required (use the git commit SHA)}"
if [ "$IMAGE_TAG" = "latest" ]; then echo "refusing mutable tag 'latest'" >&2; exit 2; fi

RELEASE="${RELEASE:-jenie-helpdesk}"
NAMESPACE="${NAMESPACE:-jenie-$ENV_NAME}"
HELM_TIMEOUT="${HELM_TIMEOUT:-5m}"
CHART="$(cd "$(dirname "$0")/.." && pwd)/infra/helm/jenie-helpdesk"

args=(-n "$NAMESPACE" -f "$CHART/values-$ENV_NAME.yaml" --set "image.tag=$IMAGE_TAG")
if [ -n "${REGISTRY_PREFIX:-}" ]; then
  args+=(--set "image.apiRepository=${REGISTRY_PREFIX}jenie-helpdesk-api"
    --set "image.workerRepository=${REGISTRY_PREFIX}jenie-helpdesk-worker")
fi
if [ -n "${PULL_SECRET:-}" ]; then args+=(--set-json "imagePullSecrets=[{\"name\":\"$PULL_SECRET\"}]"); fi
if [ -n "${INGRESS_HOST:-}" ]; then args+=(--set "ingress.host=$INGRESS_HOST"); fi
if [ -n "${EXTRA_HELM_ARGS:-}" ]; then read -r -a extra <<<"$EXTRA_HELM_ARGS"; args+=("${extra[@]}"); fi

summary() { if [ -n "${GITHUB_STEP_SUMMARY:-}" ]; then echo "$*" >>"$GITHUB_STEP_SUMMARY"; fi; echo "$*"; }

# Revision live before this deploy (empty on first install).
previous=""
if status_json="$(helm status "$RELEASE" -n "$NAMESPACE" -o json 2>/dev/null)"; then
  previous="$(printf '%s' "$status_json" | python3 -c 'import json,sys; print(json.load(sys.stdin)["version"])')"
fi
summary "deploy: env=$ENV_NAME namespace=$NAMESPACE tag=$IMAGE_TAG previous_revision=${previous:-none}"

echo "== helm upgrade --install (--rollback-on-failure)"
if ! helm upgrade --install "$RELEASE" "$CHART" "${args[@]}" --rollback-on-failure --timeout "$HELM_TIMEOUT"; then
  summary "FAILED: upgrade failed; Helm rolled back automatically (--rollback-on-failure)."
  exit 1
fi

echo "== rollout status"
kubectl -n "$NAMESPACE" rollout status "deploy/${RELEASE}-api" --timeout="$HELM_TIMEOUT"

echo "== post-deploy smoke test (helm test)"
if helm test "$RELEASE" -n "$NAMESPACE" --timeout 3m; then
  summary "OK: $ENV_NAME deployed at tag $IMAGE_TAG and smoke test passed."
  exit 0
fi

kubectl -n "$NAMESPACE" logs "pod/${RELEASE}-smoke-test" --tail=20 || true
if [ -n "$previous" ]; then
  summary "FAILED: smoke test failed; rolling back to revision $previous."
  helm rollback "$RELEASE" "$previous" -n "$NAMESPACE" --wait --timeout "$HELM_TIMEOUT"
else
  summary "FAILED: smoke test failed on a first install; there is no previous revision to roll back to."
fi
exit 1
