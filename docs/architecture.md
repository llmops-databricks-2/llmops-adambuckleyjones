# Referee AI architecture

Referee AI answers match situations from the IFAB Laws of the Game 2026/27, citing the Law, section and page.
Diagrams: https://claude.ai/artifact/4UzwdQTspMLCQMTsc8ci8L. Stages and progress: `plan.md`.

## One question, end to end

The agent is `RefereeAgent` (`src/referee_ai/agent.py`), an MLflow `ResponsesAgent` behind the MLflow `AgentServer`
in one Databricks App. Code fixes the sequence; the model gets one choice.

| Step | Who | What | Span |
|---|---|---|---|
| 1 | Code | Load the session's earlier questions and answers from Lakebase | `memory_load` |
| 2 | Code + model | Rewrite a follow-up into a standalone question, only when there is history | `rewrite` |
| 3 | Code | Hybrid search (vector 0.7, full text 0.3) over all 17 Laws, no Law filter | `search_laws` (retriever) |
| 4 | Code | Refuse without a model call if the top score is below `refusal_threshold` (0.40) and no Law is named | `relevance_guardrail` |
| 5 | Model | Answer with citations; may search again for a missing part or ask Genie, at most 4 calls | `answer`, `call_llm`, `execute_tool` |
| 6 | Code | Save only the question and the final answer | `memory_save` |

The model is `course_ops.gateway.chat` (gpt-oss-120b) through the AI Gateway. Each `call_llm` span carries its token
usage (`mlflow.chat.tokenUsage`), which monitoring prices.

## Components and stores

| Component | Where | Read or written by |
|---|---|---|
| Chat page (`src/agent_server/chat.html`) | `GET /` of the App | The referee's browser; posts to `/responses` on the same origin |
| `RefereeAgent` | Databricks App `referee-adambuckleyjones-<target>`, runs as `sp-deploy-adambuckleyjones-<target>` | `/responses` and `/invocations` |
| `laws_chunks_synced` | Lakebase pgvector, synced copy of the UC table `laws_chunks` (138 chunks) | `search_laws`, every question |
| `session_messages` | Lakebase table | The agent, at the start and end of each turn, by `session_id` |
| Genie space over managed MCP | UC tables `laws`, `laws_chunks` through a SQL warehouse, Laws text hidden | The model, for structured lookups only |
| MLflow traces | UC tables `llmops_otel_spans`, `llmops_otel_annotations` | Evaluation, monitoring, the dashboard |
| App telemetry | UC tables `app_otel_logs`, `app_otel_metrics`, `app_otel_spans` | `18_app_telemetry` |
| `referee_eval` | MLflow evaluation dataset in UC, built from `data/eval/referee_eval.yml` | `15_evaluate` |

The data pipeline (`laws_ingest`: parse, split, embed, sync) runs once per edition of the Laws. The evaluation data
is rebuilt when its spec in git changes; IFAB text stays in the dev table `ifab_faqs`, never in the repo.

## Deployment

| Target | Schema | Deployed by |
|---|---|---|
| dev | `llmops_dev.adambuckleyjones` | The laptop: `databricks bundle deploy -t dev` |
| acc | acc catalog, read-only for the student | GitHub Actions on push to `main`, as the acc service principal over OIDC |
| prd | prd catalog, read-only for the student | GitHub Actions after acc passes and a reviewer approves the `prd` environment |

- **CI** (`.github/workflows/ci.yml`): pre-commit and pytest on every pull request.
- **CD** (`cd.yml` calling `deploy-environment.yml`), started by hand as in the course: `bundle deploy`, then
  `release_data`, then the evaluation on acc only (about 150 gateway calls) and the App invoke job on both. One
  release at a time (`concurrency: databricks-release`).
- **Data is promoted, not rebuilt.** The Laws tables are built once per edition in dev from the PDF. `release_data`
  (`notebooks/19_release_data.py`) deep-clones `laws`, `laws_chunks`, `laws_chunks_fixed` and `ifab_faqs` from dev
  into acc, and from acc into prd, pinned to the source version read at the start of the run. Each environment then
  builds what it owns: its synced tables, session memory table, trace grants and evaluation dataset. Each run grants
  the next environment's service principal `SELECT` on its copies; the one-off catalog and schema grants come from a
  dev run by the owner.
- **One Lakebase database per environment.** The three environments share one Lakebase project and branch, and
  synced tables land in a Postgres schema named after the UC schema, the same in every catalog. So dev keeps
  `databricks_postgres` and acc and prd use `referee_acc` and `referee_prd` (`lakebase_database` in
  `project_config.yml`), created by the synced tables job.
- **The App** is built from the `app_deployment/` snapshot that the bundle build prepares. Its own service principal
  only reads the two UC credential secrets; the agent then runs as the deployment service principal.
- **The workspace stops apps every hour**, so `16_app_invoke` starts, deploys, calls and stops the App, and waits
  30 s before stopping so the last request's spans are exported.

## Observability

| Layer | What | Where |
|---|---|---|
| Before deployment | Domain judge, code checks and step checks on `referee_eval` | `15_evaluate`, `evaluation.py` |
| Runtime guardrail | Refusal below the threshold, traced with the top score | `relevance_guardrail` span |
| After deployment | `cites_a_law` on every App trace, `RetrievalGroundedness` on a stable 10% sample, written back as trace feedback | `17_monitoring`, job `monitoring` |
| Live view | One row per App trace: latency, spans, model calls, tokens, cost, refusal, Genie, errors, scores | View `referee_monitoring_live` |
| Dashboard | Counters with hourly sparklines, requests and latency per hour, recent traces | "Referee AI App monitoring" (`resources/monitoring_dashboard.yml`) |
| App logs | Build, system, App and HTTP log lines | `app_otel_logs`; findings in `docs/app_logs_and_metrics.md` |

Cost is estimated from tokens, as there is no `system.billing` access: 2.143 DBU per million input tokens and 8.571
per million output tokens, at $0.07 per DBU. On 7 Dec that was about $0.69 per 1,000 requests.

## Decisions

Each line is a decision, its reason, and when it was made.

1. **Mostly a fixed workflow** (6 Nov, with Maria). Referee questions are narrow; dynamic tool choice costs model
   calls, latency and failure paths. The model only decides whether to search again or ask Genie.
2. **Always search first** (6 Nov). With no retrieval the model got 2 of 5 referee questions wrong and invented a
   page (`gateway_experiment.html`).
3. **Refuse in code below a threshold** (4 Nov). Hybrid scores aren't calibrated, so the threshold comes from IFAB
   questions against off-topic ones (`13_retrieval_check`).
4. **Rewrite follow-ups before the search** (4 Nov). The raw follow-up missed the second-caution section; the
   rewrite found it. The referee's own question is the one answered and saved.
5. **No Law filter, no section tool** (6 Nov). A wrong filter hides the right section; hybrid search already finds it.
6. **Genie for structured lookups only, Laws text hidden** (4 Nov). With the text visible Genie answered match
   situations and got 2 of 4 wrong.
7. **History is questions and answers only** (week 3). Small, and no retrieved text stored twice.
8. **One App for the UI and the agent** (6 Nov, with Maria). Easier to debug than a serving endpoint; the load is low.
9. **One conversation per browser tab, no `user_id`** (7 Dec). The chat page keeps a random `session_id` in
   `sessionStorage`. Per-user history needs the caller's identity from the Apps proxy, and is cut for time.
10. **Traces in Unity Catalog, least privilege** (5 Nov). The service principal gets `SELECT, MODIFY` on the trace
    tables only; traces hold questions, answers and Laws text, a random session id, and no user id.
11. **Cheap checks on everything, judges on a sample** (7 Dec, lecture 6). `cites_a_law` costs nothing; the
    groundedness judge is a model call, so it runs on a stable 10% sample chosen by a hash of the trace id.
12. **Evaluate on acc only in CD** (7 Dec). The evaluation costs about 150 gateway calls; prd only checks that the
    deployed App answers.
13. **Promote data with `DEEP CLONE`, one Lakebase database per environment** (13 Dec). Copying is simpler than
    rebuilding from the PDF in every environment, and an independent copy keeps prd stable while dev changes; prd
    copies acc, so it gets the data acc was evaluated on. `ifab_faqs` is copied too, so acc evaluates on all rows; it
    stays inside the course workspace.
