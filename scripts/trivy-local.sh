#!/usr/bin/env bash
# Run the same Trivy checks as CI, locally, using only Docker (no Trivy install).
#
#   scripts/trivy-local.sh            # scan repo + Helm chart + locally built images
#   IMAGES="img1 img2" scripts/trivy-local.sh
#
# Gate (same as CI): exit 1 on HIGH/CRITICAL findings that HAVE an upstream fix.
# Unfixed OS CVEs are listed in SECURITY.md instead of failing the build.
set -euo pipefail

TRIVY_IMAGE="aquasec/trivy:0.76.2"
IMAGES="${IMAGES:-jenie-helpdesk-api:local jenie-helpdesk-worker:local}"
cache="${TRIVY_CACHE_DIR:-${XDG_CACHE_HOME:-$HOME/.cache}/trivy-docker}"
mkdir -p "$cache"
cd "$(git rev-parse --show-toplevel)"
status=0

trivy() { docker run --rm -v "$cache:/root/.cache" "$@"; }

echo "== 1/3 filesystem: dependencies, secrets, Dockerfile misconfiguration (HIGH,CRITICAL)"
trivy -v "$PWD:/src:ro" "$TRIVY_IMAGE" fs --quiet --scanners vuln,secret,misconfig \
  --severity HIGH,CRITICAL --exit-code 1 \
  --skip-dirs .venv,.fastembed_cache,.pytest_cache,.ruff_cache,.git /src || status=1

for env in dev prod; do
  echo "== 2/3 Helm chart ($env values) misconfiguration (HIGH,CRITICAL)"
  trivy -v "$PWD:/src:ro" "$TRIVY_IMAGE" config --quiet --severity HIGH,CRITICAL --exit-code 1 \
    --helm-values "/src/infra/helm/jenie-helpdesk/values-$env.yaml" --helm-set image.tag=scan \
    /src/infra/helm/jenie-helpdesk || status=1
done

for image in $IMAGES; do
  echo "== 3/3 image $image (HIGH,CRITICAL with a fix available)"
  trivy -v /var/run/docker.sock:/var/run/docker.sock "$TRIVY_IMAGE" image --quiet \
    --scanners vuln,secret --severity HIGH,CRITICAL --ignore-unfixed --exit-code 1 "$image" || status=1
done

if [ "$status" -eq 0 ]; then echo "PASS"; else echo "FAIL: see findings above" >&2; fi
exit "$status"
