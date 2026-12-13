# App logs and metrics: Referee AI, 7 Dec 2026

The dev App `referee-adambuckleyjones-dev` exports its own OpenTelemetry to three UC tables
(`telemetry_export_destinations` in `resources/agent_app.yml`). They are separate from the MLflow trace tables
`llmops_otel_*` that the monitoring view reads. Notebook `notebooks/18_app_telemetry.py` (job `app_telemetry`) runs
read-only queries over them. Data: three App starts via `app_invoke`, 15:39 to 16:00 UTC. Job run 1066676589386021.

## What each table holds

| Table | Rows | Content |
|---|---|---|
| `app_otel_logs` | 1,318 (+3 auth events) | One row per log line. `attributes['app.log_source']` is BUILD, SYSTEM, APP or HTTP; `attributes['app.deployment_id']` ties lines to a deployment. Auth events (`event.name = app.auth`) have no `service_name` and carry the caller's user id. |
| `app_otel_metrics` | 0 | Nothing: no instrumentation in the App writes metrics. |
| `app_otel_spans` | 0 | Nothing: the agent's spans go to the MLflow tables `llmops_otel_spans` (31 root traces in the same window). |

## Numbers from the run

| Source | Lines | What it is |
|---|---|---|
| BUILD | 1,174 (89%) | Source sync, `uv` install output split into fragments, security scan, "Deployment successful" |
| APP | 107 | uvicorn lifecycle and access lines, loguru lines from `referee_ai.memory` |
| HTTP | 33 | Proxy access lines: 32 `POST /responses 200`, 1 `GET / 200` |
| SYSTEM | 4 | "Starting Databricks Apps runtime" |

- Severity: 1,076 `UNKNOWN`, 236 `INFO`, 6 `ERROR`, no warnings. Loguru lines arrive as `UNKNOWN`: the parser only
  reads the `INFO:`/`[INFO]` prefixes of uvicorn and the runtime.
- 6 deployments for 3 App starts, 6 server starts, 4 runtime starts.
- uvicorn access lines: 33 `POST /responses 200`, 1 `GET / 200`, 6 `HEAD /` probes (4 x 404, 2 x 405).

## Findings

1. **The only errors are `[ERROR] Security scan failed: scanner run failed`**, once per deployment (6). Each
   deployment still logs "Deployment successful", so the scan failing doesn't block a deploy. Worth raising: a
   security gate that fails open.
2. **Each start deploys twice.** The first deployment runs, answers the readiness probe, and is shut down 4 to 11
   seconds later; the second serves the traffic. All requests land on the second deployment.
3. **HTTP access lines are best-effort.** uvicorn logged 33 `POST /responses`, the proxy 32, MLflow has 31 root
   traces for the same window. Counting requests from one source understates or double-counts: use uvicorn lines (or
   traces) for counts, never proxy + uvicorn together. No 4xx/5xx from the proxy in this window.
4. **No HTTP metrics without instrumentation.** `app_otel_metrics` is empty: the platform exports logs, not request
   counts or latency. Rate and latency monitoring needs app-side OTel metrics (the course's `http_metrics.py`
   middleware, skipped here) plus an outside probe for requests rejected before the App. Latency today comes only from
   MLflow spans in `referee_monitoring_live`.
5. **Readiness probe hits `HEAD /`**, which returned 404 before `chat.html` was added and 405 after (the route only
   accepts GET). Harmless (the App starts), but a `HEAD`-capable route or a `/health` endpoint would make the probe
   meaningful and keep these lines out of error searches.

## Notes

- BUILD lines are 89% of the volume and mostly noise; filter on `app.log_source IN ('APP', 'HTTP')` for runtime
  questions.
- Proxy lines and auth events contain user identifiers. The notebook logs parsed fields and counts only; check table
  access before sharing raw rows.
