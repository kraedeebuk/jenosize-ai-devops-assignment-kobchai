#!/usr/bin/env bash
# Post-start smoke test for a running Jenie Helpdesk API.
#
#   scripts/smoke-test.sh                                   # http://localhost:8000
#   BASE_URL=http://127.0.0.1:8088 HOST_HEADER=jenie-dev.local scripts/smoke-test.sh
#   CHECK_METRICS=0 ...    # skip /metrics (it is deliberately not routed through the Ingress)
#
# Checks: /healthz, /readyz, /ask returns a source and labels the mock, bad input is rejected,
# /ingest is idempotent (skip with CHECK_INGEST=0), /metrics exposes jenie_* series.
# Exit 0 only if every check passes.
set -uo pipefail

BASE_URL="${BASE_URL:-http://localhost:8000}"
CHECK_METRICS="${CHECK_METRICS:-1}"
CHECK_INGEST="${CHECK_INGEST:-1}"
hdr=()
[ -n "${HOST_HEADER:-}" ] && hdr=(-H "Host: ${HOST_HEADER}")
fail=0

ok()  { echo "ok   - $1"; }
bad() { echo "FAIL - $1" >&2; fail=1; }

# curl wrapper: prints "<body>\n<http code>"
call() { curl -sS --max-time 30 "${hdr[@]}" -w '\n%{http_code}' "$@" 2>&1; }
code() { tail -n1 <<<"$1"; }
body() { sed '$d' <<<"$1"; }

r=$(call "$BASE_URL/healthz");  [ "$(code "$r")" = 200 ] && ok "/healthz 200" || bad "/healthz -> $(code "$r")"
r=$(call "$BASE_URL/readyz");   [ "$(code "$r")" = 200 ] && ok "/readyz 200 (DB reachable)" || bad "/readyz -> $(code "$r")"

r=$(call -X POST "$BASE_URL/ask" -H 'Content-Type: application/json' -d '{"query":"How do I reset my password?"}')
if [ "$(code "$r")" = 200 ] && body "$r" | grep -q '"title"' && body "$r" | grep -q '"provider":"mock"'; then
  ok "/ask 200 with a retrieved source, provider=mock"
else
  bad "/ask -> $(code "$r"): $(body "$r" | head -c 200)"
fi

r=$(call -X POST "$BASE_URL/ask" -H 'Content-Type: application/json' -d '{"query":""}')
[ "$(code "$r")" = 422 ] && ok "/ask rejects empty query (422)" || bad "empty query -> $(code "$r")"

if [ "$CHECK_INGEST" = 1 ]; then
  r=$(call -X POST "$BASE_URL/ingest")
  if [ "$(code "$r")" = 200 ] && body "$r" | grep -q '"files_indexed":0' && body "$r" | grep -q '"failure_count":0'; then
    ok "/ingest is idempotent (0 files re-indexed, 0 failures)"
  else
    bad "/ingest -> $(code "$r"): $(body "$r" | head -c 200)  (files_indexed must be 0 on a re-run)"
  fi
fi

if [ "$CHECK_METRICS" = 1 ]; then
  r=$(call "$BASE_URL/metrics")
  if [ "$(code "$r")" = 200 ] && body "$r" | grep -q '^jenie_'; then ok "/metrics exposes jenie_* series"; else bad "/metrics -> $(code "$r")"; fi
fi

[ "$fail" = 0 ] && echo "SMOKE TEST PASS" || echo "SMOKE TEST FAIL" >&2
exit "$fail"
