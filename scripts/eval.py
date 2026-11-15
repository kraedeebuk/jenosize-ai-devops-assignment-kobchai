#!/usr/bin/env python3
"""Lightweight RAG evaluation against a running Jenie Helpdesk API.

This is an assignment-sized sanity check, NOT a rigorous retrieval benchmark: a handful of
hand-written queries, an expected source title per query (top-K membership), and optional
keyword checks on the (mock) answer. It catches regressions such as a broken embedding model,
an empty index or a retrieval threshold that rejects everything. It says nothing about recall
on a real corpus.

Usage:
    python scripts/eval.py                          # http://localhost:8000
    python scripts/eval.py --base-url http://127.0.0.1:8088 --host-header jenie-dev.local
    python scripts/eval.py --json report.json

Exit code: 0 if every required check passes, 1 if any fails, 2 if the API is unreachable.
Standard library only, so it runs without installing anything.
"""

from __future__ import annotations

import argparse
import json
import statistics
import sys
import time
import urllib.error
import urllib.request
from dataclasses import dataclass, field


@dataclass
class Case:
    query: str
    expected_source: str | None  # title that must appear among the returned sources
    expect_no_source: bool = False  # off-topic: the API must report no relevant source
    keywords: list[str] = field(default_factory=list)  # all must appear in the answer


# Titles are the first heading of each file in data/docs/.
CASES = [
    Case("How do I reset my password?", "Password Reset Guide"),
    Case(
        "My account got locked after too many sign-in attempts",
        "Account Access and Sign-in Problems",
    ),
    Case("How can I change my email address on my profile?", "Updating Your Account Profile"),
    Case("How do I open a new support ticket and attach screenshots?", "Creating a Support Ticket"),
    Case("Where can I see the progress of my ticket?", "Checking Ticket Status"),
    Case("I was charged twice, who do I tell?", "Billing Questions"),
    Case("How do I cancel my subscription?", "Changing or Cancelling Your Subscription"),
    Case("Is there a status page for outages?", "Service Availability and Status"),
    Case("What is the recipe for tom yum soup?", None, expect_no_source=True),
]


def post_json(url: str, payload: dict, headers: dict, timeout: float) -> tuple[int, dict, float]:
    req = urllib.request.Request(  # noqa: S310 - scheme validated in main()
        url,
        data=json.dumps(payload).encode(),
        headers={"Content-Type": "application/json", **headers},
        method="POST",
    )
    t0 = time.perf_counter()
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:  # noqa: S310
            body = json.loads(resp.read() or b"{}")
            return resp.status, body, (time.perf_counter() - t0) * 1000
    except urllib.error.HTTPError as e:
        try:
            body = json.loads(e.read() or b"{}")
        except ValueError:
            body = {}
        return e.code, body, (time.perf_counter() - t0) * 1000


def evaluate(case: Case, base: str, headers: dict, timeout: float) -> dict:
    status, body, wall_ms = post_json(f"{base}/ask", {"query": case.query}, headers, timeout)
    titles = [s["title"] for s in body.get("sources", [])] if status == 200 else []
    checks: dict[str, bool] = {"http_200": status == 200}
    if status == 200:
        if case.expect_no_source:
            checks["no_relevant_source"] = len(titles) == 0
        elif case.expected_source:
            checks["expected_source_in_results"] = case.expected_source in titles
            checks["top1_is_expected"] = bool(titles) and titles[0] == case.expected_source
        answer = body.get("answer", "").lower()
        for kw in case.keywords:
            checks[f"keyword:{kw}"] = kw.lower() in answer
        checks["labelled_mock"] = body.get("provider") == "mock"
    # top1 is informational: only the "required" checks decide pass/fail
    required = {k: v for k, v in checks.items() if k != "top1_is_expected"}
    return {
        "query": case.query,
        "expected": case.expected_source or "(no relevant source)",
        "status": status,
        "sources": body.get("sources", []) if status == 200 else [],
        "server_latency_ms": body.get("latency_ms"),
        "wall_latency_ms": round(wall_ms, 1),
        "checks": checks,
        "passed": all(required.values()),
    }


def main() -> int:
    p = argparse.ArgumentParser(
        description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter
    )
    p.add_argument("--base-url", default="http://localhost:8000")
    p.add_argument("--host-header", help="Host header (for testing through an Ingress)")
    p.add_argument("--timeout", type=float, default=30.0)
    p.add_argument("--json", metavar="FILE", help="also write the full report as JSON")
    p.add_argument(
        "--pause", type=float, default=1.1, help="seconds between queries (rate limit is 60/min)"
    )
    args = p.parse_args()
    base = args.base_url.rstrip("/")
    if not base.startswith(("http://", "https://")):
        print("ERROR: --base-url must start with http:// or https://", file=sys.stderr)
        return 2
    headers = {"Host": args.host_header} if args.host_header else {}

    try:
        ready_req = urllib.request.Request(f"{base}/readyz", headers=headers)  # noqa: S310
        with urllib.request.urlopen(ready_req, timeout=10) as r:  # noqa: S310
            ready = r.status == 200
    except (urllib.error.URLError, OSError) as e:
        print(f"ERROR: API not reachable at {base}: {e}", file=sys.stderr)
        return 2
    if not ready:
        print("ERROR: /readyz is not 200", file=sys.stderr)
        return 2

    results = []
    for i, case in enumerate(CASES, 1):
        r = evaluate(case, base, headers, args.timeout)
        results.append(r)
        mark = "PASS" if r["passed"] else "FAIL"
        got = ", ".join(f"{s['title']} ({s['score']:.2f})" for s in r["sources"]) or "(none)"
        print(f"[{mark}] {i}. {case.query}")
        print(f"       expected: {r['expected']}")
        print(f"       sources : {got}")
        print(
            f"       latency : server {r['server_latency_ms']} ms, "
            f"wall {r['wall_latency_ms']} ms, http {r['status']}"
        )
        for name, ok in r["checks"].items():
            print(f"       - {'ok ' if ok else 'BAD'} {name}")
        time.sleep(args.pause)

    passed = sum(r["passed"] for r in results)
    top1 = sum(r["checks"].get("top1_is_expected", False) for r in results)
    on_topic = sum(1 for c in CASES if not c.expect_no_source)
    walls = sorted(r["wall_latency_ms"] for r in results)
    print("\n== Summary ==")
    print(f"queries passed : {passed}/{len(results)}")
    print(f"top-1 correct  : {top1}/{on_topic} on-topic queries (informational)")
    print(f"latency (wall) : median {statistics.median(walls):.0f} ms, max {walls[-1]:.0f} ms")
    print(
        "note: lightweight assignment evaluation, not a retrieval benchmark; "
        "answers come from a MOCK provider."
    )
    if args.json:
        with open(args.json, "w") as f:
            json.dump({"passed": passed, "total": len(results), "results": results}, f, indent=2)
    return 0 if passed == len(results) else 1


if __name__ == "__main__":
    sys.exit(main())
