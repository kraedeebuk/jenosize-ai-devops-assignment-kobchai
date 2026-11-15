# Service level objectives

Scope: the `/ask` endpoint of the Jenie Helpdesk API. These are **proposed targets for a demo**:
there is no real traffic, no customer contract and no 30-day history, so nothing here is a measured
production result. What *was* verified is that the SLI queries run, that the alert rules are valid
and behave correctly under synthetic input (promtool), and how they reacted in one controlled outage
on the local Compose stack (see "Verification").

## SLIs and SLOs

| | SLI (what is measured) | SLO (target) | Window |
|---|---|---|---|
| **Availability** | share of `/ask` requests that do **not** end in HTTP 5xx: `1 - 5xx / total` | **99.5 %** | 30 days (rolling) |
| **Latency** | share of `/ask` requests completed within **1 s** (histogram bucket `le="1.0"`); equivalent to "p95 ≤ 1 s" | **95 %** within 1 s | 30 days (rolling) |

Decisions behind the definitions:

* **4xx are not failures of the service.** Validation errors (422) and rate-limit rejections (429) are
  the client's doing, so they stay in the denominator but never count as errors. If rate limiting
  itself were wrong (limits too low), that would not be visible in this SLI, a known blind spot.
* **503 from a database outage counts as an error**: the user got no answer.
* Latency is measured server-side from request start to response (FastAPI middleware); it excludes
  network time to the client and queueing in front of the pod.
* 99.5 % / 1 s were chosen to be demonstrable on a laptop, not derived from user research. A mock
  provider answers in ~10 ms, so the latency SLO is easy; a real LLM would force a different target.

### Metric sources

| SLI | PromQL (1 h window) |
|---|---|
| Availability | `1 - sum(rate(jenie_http_errors_total{route="/ask"}[1h])) / sum(rate(jenie_http_requests_total{route="/ask"}[1h]))` |
| Latency | `sum(rate(jenie_http_request_duration_seconds_bucket{route="/ask",le="1.0"}[1h])) / sum(rate(jenie_http_request_duration_seconds_count{route="/ask"}[1h]))` |

`jenie_http_errors_total` counts responses with status ≥ 500. The latency histogram has a bucket
exactly at 1.0 s, which is what makes the "within 1 s" ratio exact rather than interpolated.

## Error budget

| SLO | Budget | In a 30-day window |
|---|---|---|
| Availability 99.5 % | 0.5 % of requests may fail | 216 minutes of total outage-equivalent, or 1 failed request in 200 |
| Latency 95 % ≤ 1 s | 5 % of requests may be slower than 1 s | 1 slow request in 20 |

**Burn rate** = observed error ratio ÷ budget ratio (0.5 %). Burn rate 1 spends exactly the budget over
30 days; 14.4 spends 2 % of the monthly budget in one hour; 6 spends 5 % in six hours.

**Policy (proposal, not enforced by tooling):** if more than 100 % of the monthly budget is spent,
freeze feature releases and work only on reliability until the budget recovers; if less than 25 % is
left, require extra review for risky changes.

## How alerts and the dashboard tie to the SLOs

| Alert (`observability/prometheus/alerts.yml`) | Fires when | Relates to | Severity |
|---|---|---|---|
| `JenieAvailabilityFastBurn` | `/ask` 5xx ratio > 7.2 % (14.4× burn) over **1 h and** 5 m, for 2 m | availability SLO: page-worthy, budget gone in ~2 days if sustained | critical |
| `JenieAvailabilitySlowBurn` | ratio > 3 % (6× burn) over **6 h and** 30 m, for 15 m | availability SLO: ticket-worthy, slow leak | warning |
| `JenieApiHighP95Latency` | `/ask` p95 > 1 s over 5 m, for 5 m | latency SLO threshold (direct threshold alert, **not** a burn-rate alert) | warning |
| `JenieApiHighErrorRate` | 5xx ratio > 5 % over 5 m (all routes), with traffic > 0.05 req/s | fast symptom detector; overlaps with fast burn | critical |
| `JenieApiDown` | scrape target down for 1 m | availability (no data at all) | critical |
| `JenieRetrievalSlow` | retrieval p95 > 0.5 s for 10 m | a cause of latency SLO burn (diagnostic) | warning |

The two windows in each burn-rate alert are deliberate: the long window shows the problem is
sustained (a 3-minute blip inside a healthy hour does not page), the short window shows it is
still happening (an incident that ended stops alerting quickly).

Dashboard (`Jenie Helpdesk AI - API & RAG`): the bottom row shows the availability SLI (1 h), the
latency SLI (1 h) and the burn rate on 1 h and 6 h windows, with threshold lines at 6 and 14.4. The
upper panels (error rate, p95, retrieval time) are the diagnostics behind those numbers.

## Limits of this setup (read before relying on it)

* **No Alertmanager.** Alerts become visible in Prometheus and Grafana; nobody is paged or emailed.
* **Retention is 7 days** in the Compose Prometheus, so a true 30-day SLI/budget cannot be computed
  from it. The dashboard shows 1 h/6 h windows only; a month-long budget needs longer retention or
  recording rules shipped to long-term storage.
* **Counters reset on pod restart** and series are per pod; `sum(rate(...))` handles resets but not
  a scrape gap. A `JenieApiDown` period leaves a hole in the SLI rather than counting as downtime.
* With two or more replicas the rate-limit is per pod (SECURITY.md), which changes who sees 429s but
  not the 5xx-based availability SLI.
* One route is covered; `/ingest`, `/readyz` and `/healthz` have no SLO.
* Thresholds were not tuned on real traffic.

## Verification

* `promtool check rules` and `promtool test rules` (see `observability/prometheus/tests/alerts_test.yml`):
  fast burn fires on a sustained 10 % failure rate; a 3-minute outage inside a healthy hour does **not**
  fire it; 5 % failures over 8 h fire the slow burn but not the fast burn; healthy traffic with 429s fires
  neither. The tests were also run against deliberately broken copies of the rules (threshold made
  unreachable; 4xx counted as errors) and failed as they should.
* **Live outage run (Compose, 2026-11-15):** after normal traffic (the `eval.py` run), Postgres was
  stopped and `/ask` was called once per second for 270 s; every call returned **503** (270/270).
  Afterwards Prometheus reported 1 h burn rate 183.6 and 5 m burn rate 200 (budget 0.5 %), and
  `/api/v1/alerts` showed `JenieAvailabilityFastBurn`, `JenieAvailabilitySlowBurn`,
  `JenieApiHighErrorRate` and `JenieApiHighP95Latency` all **firing** (the 503s took about 2.5-3 s each
  because of the connection-pool acquire timeout, which is why the p95 alert fired too). Postgres
  was then restarted and `/readyz` returned 200 again.
* Caveats of that run: the 1 h and 6 h windows held only a few minutes of data, so both burn-rate
  alerts fired much sooner than they would on a system with a full history of healthy traffic, and
  the starting SLI (0.972) was already below 1 because earlier test outages were still in Prometheus'
  stored data. It demonstrates that the rules evaluate and fire end to end, not realistic
  time-to-detect. No notification was delivered (no Alertmanager).
* All 16 dashboard panel queries were executed against Prometheus and are valid; the three new SLO
  panels were confirmed to load in Grafana (16 panels) but were **not inspected visually**.
