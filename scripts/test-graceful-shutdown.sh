#!/usr/bin/env bash
# Graceful-shutdown test for the Compose stack: stop the API while a /ask request is in flight.
#
#   HOLD=8 scripts/test-graceful-shutdown.sh
#
# How: a PostgreSQL ACCESS EXCLUSIVE lock on `chunks` (held HOLD seconds) makes /ask block inside the
# API; `docker compose stop api` is then issued. PASS = the blocked request still gets HTTP 200, a new
# request during shutdown is refused, and the container exits 0. It is a test of the Compose path
# (stop_grace_period 30s); the Kubernetes path (preStop + SIGTERM) was tested separately, see
# infra/helm/jenie-helpdesk/README.md. HOLD must be below uvicorn's 20 s graceful window.
# Requires: the stack up (`docker compose up -d`), curl. Leaves the API stopped; run `docker compose up -d api`.
set -uo pipefail
cd "$(git rev-parse --show-toplevel)" || exit 2
HOLD="${HOLD:-8}"
BASE_URL="${BASE_URL:-http://localhost:8000}"
now() { date +%s.%N; }
t0=$(now)
ts() { awk -v a="$(now)" -v b="$t0" -v m="$1" 'BEGIN{printf "%6.2fs  %s\n", a-b, m}'; }
tmp=$(mktemp -d); trap 'rm -rf "$tmp"' EXIT

cid=$(docker compose ps -q api)
[ -n "$cid" ] || { echo "api container is not running" >&2; exit 2; }
[ "$(curl -s -o /dev/null -w '%{http_code}' "$BASE_URL/readyz")" = 200 ] || { echo "API not ready" >&2; exit 2; }

docker compose exec -T postgres sh -c "psql -U \"\$POSTGRES_USER\" -d \"\$POSTGRES_DB\" -qc \"BEGIN; LOCK TABLE chunks IN ACCESS EXCLUSIVE MODE; SELECT pg_sleep($HOLD); COMMIT;\"" >/dev/null 2>&1 &
lockpid=$!
sleep 1.5; ts "chunks table locked for ${HOLD}s"
curl -s -o "$tmp/body" -w '%{http_code} %{time_total}' -X POST "$BASE_URL/ask" \
  -H 'Content-Type: application/json' -d '{"query":"How do I reset my password?"}' >"$tmp/res" &
reqpid=$!
sleep 1; ts "request in flight (blocked on the lock)"
docker compose stop api >"$tmp/stop.log" 2>&1 &
stoppid=$!
ts "docker compose stop api issued"
sleep 1
new=$(curl -s -o /dev/null -m 3 -w '%{http_code}' -X POST "$BASE_URL/ask" -H 'Content-Type: application/json' -d '{"query":"x"}')
ts "new request during shutdown -> HTTP $new (000 = connection refused)"
wait "$reqpid"; res=$(cat "$tmp/res"); ts "in-flight request finished: HTTP/seconds = $res"
wait "$stoppid"; wait "$lockpid"
exitcode=$(docker inspect -f '{{.State.ExitCode}}' "$cid"); ts "container exit code: $exitcode"

fail=0
[ "${res%% *}" = 200 ] && grep -q '"sources"' "$tmp/body" || { echo "FAIL: in-flight request did not complete with 200" >&2; fail=1; }
[ "$new" = 000 ] || { echo "FAIL: a new request was accepted during shutdown (HTTP $new)" >&2; fail=1; }
[ "$exitcode" = 0 ] || { echo "FAIL: container exit code $exitcode (137 = killed)" >&2; fail=1; }
[ "$fail" = 0 ] && echo "GRACEFUL SHUTDOWN PASS" || echo "GRACEFUL SHUTDOWN FAIL" >&2
exit "$fail"
