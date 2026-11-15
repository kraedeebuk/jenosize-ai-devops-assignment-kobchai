#!/usr/bin/env bash
# Local secret scan. Requires only Docker. Exits non-zero if anything is found.
#
#   1. guard: no .env* file (other than .env.example) is tracked by git
#   2. gitleaks over the full git history
#   3. gitleaks + Trivy secret scanner over the working tree (tracked + untracked, honouring
#      .gitignore so your local, ignored .env is NOT read)
#
# Same script runs in CI (.github/workflows/ci.yml).
set -euo pipefail

GITLEAKS_IMAGE="zricethezav/gitleaks:v8.30.1"
TRIVY_IMAGE="aquasec/trivy:0.76.2"

cd "$(git rev-parse --show-toplevel)"
status=0

echo "== 1/4 tracked .env files"
if git ls-files | grep -E '(^|/)\.env($|\.)' | grep -vE '(^|/)\.env\.example$'; then
  echo "FAIL: .env file(s) are tracked by git" >&2
  status=1
else
  echo "ok"
fi

echo "== 2/4 gitleaks: git history"
docker run --rm -v "$PWD:/repo:ro" "$GITLEAKS_IMAGE" git /repo --no-banner --redact \
  --verbose --exit-code 1 || status=1

# Snapshot of every non-ignored file (tracked + untracked), so uncommitted work is scanned and
# ignored files such as a local .env are not.
snapshot="$(mktemp -d)"
trap 'rm -rf -- "$snapshot"' EXIT
git ls-files -z --cached --others --exclude-standard | tar --null -T - -cf - | tar -xf - -C "$snapshot"
chmod -R a+rX "$snapshot"

echo "== 3/4 gitleaks: working tree"
docker run --rm -v "$snapshot:/scan:ro" "$GITLEAKS_IMAGE" dir /scan --no-banner --redact \
  --verbose --exit-code 1 || status=1

echo "== 4/4 trivy: secret scanner"
docker run --rm -v "$snapshot:/scan:ro" "$TRIVY_IMAGE" fs --quiet --scanners secret \
  --exit-code 1 /scan || status=1

if [ "$status" -eq 0 ]; then echo "PASS: no secrets found"; else echo "FAIL: see findings above" >&2; fi
exit "$status"
