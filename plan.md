# Referee AI: build plan

Staged plan for the Referee AI course project. Each stage ends with something checkable and is one pull request.
Stages 1–5 are the week 2 data work (due 21 Oct); stages 6–9 follow the course weeks (6: week 3, 7: week 4).

Architecture: `docs/architecture.md`, with diagrams at https://claude.ai/artifact/4UzwdQTspMLCQMTsc8ci8L

## Next steps (7 Dec): catching up on weeks 4–6

Workspace access ends about 10 Dec (asked Maria on 5 Dec to confirm and for a week more). Weeks 4, 5 and 6 are one
build: the traced agent feeds the app, and the app's traces feed monitoring. The next 5 days do what needs the
workspace and capture the evidence (run outputs, trace screenshots, app answers); the PR write-ups can follow.

| Day | Work | Homework |
|---|---|---|
| 1 | Commit the week 4 work so far; trace setup; `agent.py` | W4: instrument, trace destination |
| 2 | Traced run job; deploy as a Databricks App (course lecture 5 code); secret and trace permissions | W4: traced request; W5: deploy, permissions |
| 3 | Call the app, check the answer and its trace; evaluation on the 25 rows: judge, code check, step checks; retrieval check on all 598 IFAB questions (search only) | W5: call and verify; W4: evaluate; W6: app traces |
| 4 | Failure investigation and a regression row; app logs and metrics; gateway cost from system tables | W4: failure; W6: logs, metrics, cost |
| 5 | Monitoring dashboard from the MLflow live view; capture evidence; stop the app | W6: dashboard; W5: stop the app |

**Progress on 7 Dec.** Every homework item is done on dev except acc → prd, which waits on Victor:

| Homework | Status | Evidence |
|---|---|---|
| W4: instrument, trace destination, version and session metadata | Done | `agent.py` spans and tags; UC traces via `12_trace_setup` |
| W4: dataset, code checks, domain judge | Done | 28 reviewed rows; judge 2.32 → 2.57 after answering at default effort |
| W4: failure investigation, sanitized trace, regression rows | Done, uncommitted | `docs/failure_investigation.md`, `docs/failure_1_trace.json`; r26–r28 |
| W5: App, secret and trace permissions, call and verify, stop | Done | `16_app_invoke`: answer, trace id, `GET /` chat page check, App stopped |
| W5: pre-commit and pytest in CI | Done | `.github/workflows/ci.yml` |
| W5: inspect the App trace in MLflow | Done; screenshot to do (you) | `docs/app_trace.json`: trace `5fd563505f…`, 7 spans, 3.6 s, `cites_a_law` and groundedness passed |
| W5: acc → prd with OIDC and production approval | Written and configured; first run after merge (manual trigger) | `cd.yml` (acc, then prd), `deploy-environment.yml` (OIDC, environment per target); `bundle validate` passes for acc and prd. Victor (9 Dec): federation done on Databricks. GitHub `acc`/`prd` variables set 13 Dec; `prd` has required reviewers |
| W6: App traces | Done | `16_app_invoke` with `request_count=10`; telemetry export to `app_otel_*` |
| W6: evaluate production traces | Done | `17_monitoring`: `cites_a_law` on all (95%), groundedness on a 10% sample (2 of 3) |
| W6: production prices | Done, estimated | Token usage on `call_llm` spans × gpt-oss-120b list price: about $0.69 per 1,000 requests. No `system.billing` access |
| W6: dashboard from the live view | Done, check it renders | `referee_monitoring_live` view; "Referee AI App monitoring" dashboard in the bundle (`resources/monitoring_dashboard.yml`) |
| W6: App logs and metrics | Done | `18_app_telemetry` (job run 1066676589386021), `docs/app_logs_and_metrics.md`: only logs have data; 33/32/31 requests seen by uvicorn, proxy and MLflow |
| Beyond the homework: chat page | Done | `GET /` serves `src/agent_server/chat.html`: one conversation per browser tab, history in Lakebase by `session_id` |

Uncommitted since `6295946`: the failure write-up and sanitized traces, monitoring (scorers, view, job, dashboard),
token usage, the chat page, the App telemetry export and its notebook, the CD workflows, `docs/architecture.md`.
Found on 7 Dec: stopping the App at once lost the last request's root spans, so the job now waits 30 s and the view
flags partial traces (`is_complete`). PR packaging (write-up, recording, Discord) is parked.

Decided 13 Dec: acc and prd get their data from `release_data`, which deep-clones the Laws and IFAB FAQ tables from
the environment below (dev to acc, acc to prd); each environment has its own Lakebase database (`referee_acc`,
`referee_prd`), since all three share one project and branch. Checked on dev: the grants and the memory job. The
clones and the new databases first run in CD after the merge. `HEAD /` now answers 200 (tested locally). CD starts by
hand, as in the course.

**One PR for weeks 4–6** (decided 5 Dec): branch `week4`, base `week3` until PRs #2 and #5 merge, then `main`. The
description has a section per week with each homework item and its evidence, the commits are grouped by week, and
the Discord post says why it's one PR.

Left: the commits (grouped by week), the App trace screenshot, checking the dashboard renders, Victor's answer on
the OIDC federation and the acc/prd data, your review of the 25 evaluation rows, then the PR write-up, recording and
Discord post. Cut for time: the `user_id` filter (the chat page keeps one random session per tab instead), single
search against the loop, the Genie prompt against a guardrail, and a score gate on the evaluation in CD.

**Evaluation size and model cost (5 Dec), from the lectures.** Lecture 4: "Start with a manageable set, for example
10–20 carefully reviewed cases, then expand as you discover failures… Generating many similar prompts does not create
meaningful coverage." Lecture 6: "Cheap evaluations run broadly. Expensive evaluations run on a sample" (code checks
on every request, LLM judges on a 5–10% sample). So:

- The agent and its judges run only on the 25 reviewed rows (about 150 gateway calls a run), which grow by a
  regression row per failure. If more is needed later: a stable stratified sample of about 30 IFAB questions.
- All 598 distinct IFAB questions go through search only, with no chat model: a retrieval check (is an expected Law
  in the top 5?) by Law and by single or multi-Law, and the in-scope score distribution for the refusal threshold.
  The only cost is one query embedding each.

1. Architecture reviewed with Maria on 6 Nov: the design stands (Stage 6, "Review with Maria").
2. Week 4 so far, on `week4`: Genie MCP tools (`f521a23`) and the `referee_eval` dataset (`bed4b8c`).
3. PR #5 (week 3: Genie space and session memory, `week3` → `week1`) is submitted and posted on Discord, stacked on
   PR #2. Merge #2 first, then retarget #5 to `main` if GitHub doesn't.
4. PR #2 (weeks 1–2): Maria's fixes pushed on 3 Nov (logger in notebooks, job of jobs, HNSW ordering), CI passing,
   waiting for CODEOWNERS approval.
5. Retrieval follow-ups, measured on the IFAB FAQ eval set (Stage 7) instead of five questions: hybrid search with
   `websearch_to_tsquery` or key terms; re-ranking; the vector/text weights (0.7/0.3); `MAX_CHUNK_WORDS` 100/200/400
   (400 is an untuned guess; 200 gave the same hit rates on 28 Oct). Known misses: the DOGSO handball question misses
   12.4; on 4 Nov the rewritten goalkeeper follow-up ranked 12.4 5th behind Law 14, and "Sending-off offences"
   (second caution) was 10th for the rewritten question and missing from the top 15 for the raw one.
6. Stage 3: `law_changes` from the law changes pages, and its agent tool `get_law_changes`.
7. `psycopg` crashes now and then on serverless while importing (SIGABRT loading `psycopg-binary`): `synced_tables`
   on 24 Oct, the search experiment on 3 Nov; both passed when re-run. No retry for now: re-run by hand.
8. Set up the Databricks VS Code extension with profile `llmops-course` and run something from it.
9. Course workspace access ends about 10 Dec (a week or two after the course). After that the project can move to
   the Eurostar workspace or a Databricks Free or Express Edition workspace (Express gives $400 of credits for two
   weeks with a non-Gmail address).
10. Maria may run an extra session on React apps with an embedded agent (Monday 9 or 16 Nov, to be confirmed):
    useful for the week 5 UI.

**Done so far:**

- PR #2, "Weeks 1–2", on branch `week1`: Stage 1, the `referee_ai` rename, the notebook fix and the PDF split.
- The PDF is split into 17 Laws plus the law changes in `data/laws/`, with `scripts/split_laws.py` reading the page
  ranges from the contents pages. No images; near-empty pages and six diagram pages (79, 88–90, 104, 117: signals,
  goal line, handball) are dropped, so what those diagrams show isn't in the text.
- Pages keep their original numbers as PDF page labels, and `data/laws/page_map.csv` maps each file page to its
  original page for citations.
- In Databricks: the 18 split PDFs are in `laws_files/raw/`, the full PDF in `laws_files/source/` and the page map at
  `laws_files/page_map.csv`. `laws_parsed` was rebuilt by running `notebooks/1_parse_laws.py` as a job: 18 files,
  101 pages, 772 elements, no errors, and the page counts match the page map.
- The ingest runs as a bundle job, `laws_ingest` (`resources/laws_ingest.job.yml`: parse, then split), validated,
  deployed to dev and run. It prints the schema and sample rows of `laws` and `laws_chunks`.
- `notebooks/3_gateway_experiment.py` asked the chat model five referee questions through the AI Gateway with no
  retrieval: 2 right, 1 right with a made-up quote, 2 wrong (old goalkeeper rule, invented page). Results in
  `gateway_experiment.html`.
- Databricks Connect works from the venv on serverless (`laws` read from VS Code's environment).
- Week 2 (in PR #2): lecture 2 config (`databricks-gte-large-en`, `lakebase_project_id`); a fixed-size
  chunking alternative (`laws_chunks_fixed`, 261 chunks) beside the section chunks (138); both embedded and synced to
  Lakebase (`SNAPSHOT`, no Change Data Feed); semantic, filtered and hybrid search compared in
  `retrieval_experiment.html` (fixed chunks 5/5 everywhere; section chunks 4/5 semantic, 5/5 filtered by Law).
- New course workspace (`dbc-e81ca4d2-f6bd`, 3 Nov): profile re-pointed, jobs redeployed, Lakebase sync and table
  comments re-run, the search experiment gives the same hit rates.
- Week 3 (PR #5): the Genie space for structured questions and session memory in Lakebase as the dev service
  principal (Stage 6). Genie over MCP works since 4 Nov (`mcp.py`, uncommitted, goes in week 4).
- IFAB FAQs scraped once from theifab.com into `ifab_faqs` (4 Nov, code not kept): the eval set for Stage 7. They replace
  the FA exam questions, so the FA email isn't needed.
- 6 Nov: architecture and orchestration reviewed with Maria (Stage 6).

## Stage 1: get the PDF into Databricks and parse it

1. The PDF is in the repo root, `Laws of the Game 2026_27_single pages.pdf` (260 pages, 22 MB). Keep it out of git: it is
   over the 1 MB pre-commit limit and IFAB-copyrighted.
2. Change `volume: "arxiv_files"` to `"laws_files"` in `project_config.yml` for all three environments, and update
   `tests/test_config.py` to match.
3. Create the volume and upload the PDF:

   ```bash
   databricks volumes create llmops_dev adambuckleyjones laws_files MANAGED -p llmops-course
   databricks fs mkdir dbfs:/Volumes/llmops_dev/adambuckleyjones/laws_files/raw -p llmops-course
   databricks fs cp "Laws of the Game 2026_27_single pages.pdf" dbfs:/Volumes/llmops_dev/adambuckleyjones/laws_files/raw/laws_of_the_game_2026_27.pdf -p llmops-course
   ```

4. Parse it in `notebooks/1_parse_laws.py`, on serverless:

   ```sql
   CREATE OR REPLACE TABLE llmops_dev.adambuckleyjones.laws_parsed AS
   SELECT path, ai_parse_document(content) AS parsed, current_timestamp() AS parsed_at
   FROM READ_FILES('/Volumes/llmops_dev/adambuckleyjones/laws_files/raw/', format => 'binaryFile');
   ```

5. Inspect the output: element and page counts, whether the "Law 1" to "Law 17" headings come out as separate elements,
   and what happened to the offside diagrams.

**Done when:** `laws_parsed` has one row, the text of Law 11 is readable in it, and you know what the headings look
like (Stage 2 depends on it).

**Status (14 Oct): done.** 260 pages, 1,742 elements, no errors. What the parse looks like:

- Each Law is a `title` element ("Offside"), preceded by a `text` element with the number ("Law11"). Page footers also
  carry it ("Law 11 | Offside").
- Sections are numbered `section_header` elements ("1. Offside position", "2. Offside offence"), so `Law 11.1` keys
  come straight from the headers.
- Section text continues across pages after `page_footer` and `page_number` elements, so assign text to sections by
  element order and drop footers, page numbers and figures.
- The 256 figures are mostly IFAB logos and photos, with no offside diagrams in Law 11.
- The course's `_extract_chunks` keeps only `text` elements and would lose every heading, so Stage 2 needs its own
  splitter.
- The PDF already contains "Outline summary of Law changes" (p166) and "Details of all Law changes" (p169–186), plus
  the glossary (p194–207) and the practical guidelines (p208 onwards).

## Stage 2: split it into sections

1. Add `src/referee_ai/laws_processor.py`, which splits the parsed elements by law and section heading.
2. Add a unit test with a small sample of parsed JSON, so the splitter is tested without Databricks.
3. Write two Delta tables: `laws` (one row per section: law, section, title, text, pages) and `laws_chunks` (one chunk
   per subheading block, prefixed with its law and section). The Laws are static, so both are rebuilt only for a new
   edition.

**Done when:** all 17 laws are present and `Law 12.3` returns the right text.

**Status (23 Oct): done, in PR #2.** `notebooks/2_split_sections.py` ran as a job: `laws` has 86 sections
across all 17 Laws and `laws_chunks` has 138 chunks, each with its original pages. In this edition 12.3 is "Corner
kick" (p119) and disciplinary action is 12.4. Law 6 has no section 6: the signals were on the dropped diagram pages.

## Stage 3: structured data

1. Fill `law_changes` from the "Details of all Law changes" pages of the same PDF (p169–186).

**Done when:** every 2026/27 change has its Law, section and page.

Then the agent gets the tool `get_law_changes` on `law_changes` (Stage 6).

Dropped (4 Nov): the hand-built `scenarios` table and the `find_similar_scenarios` tool. IFAB's own FAQs (Stage 7)
are better ground truth than generated scenarios, and they stay eval-only: as a tool they would hand the agent the
answers it's evaluated on.

## Stage 4: embeddings and search in Lakebase

1. Embed `laws_chunks` (and the alternative `laws_chunks_fixed`) with `databricks-gte-large-en` via `ai_query`, with
   `id` as the primary key.
2. Sync both to Lakebase as synced tables (`notebooks/5_synced_tables.py`, `SNAPSHOT`), with pgvector, an HNSW
   cosine index and a GIN full-text index.
3. Search them with `src/referee_ai/vector_search.py`: semantic, filtered by Law, hybrid.

**Done when:** both chunk tables are synced and indexed, and `notebooks/6_search_experiment.py` finds the expected
section in the top 3 for at least 4 of its 5 referee questions, with semantic search, on both tables.

**Status (24 Oct): done, in PR #2.** 138 and 261 rows synced, counts match Delta. Results in
`retrieval_experiment.html`.
The earlier check, the query "handball on goal line", fails for section chunks (28 Oct): Law 1.10 and Law 16 rank
first on "goal line"; the first Law 12 chunk is 7th, 0.025 behind. Fixed chunks pass (`12.4-f15` 2nd). Same weakness
as the DOGSO miss: long section chunks dilute one specific sentence. Revisit with re-ranking and the IFAB FAQ eval set.

## Stage 5: make it reproducible

1. Bundle job `laws_ingest` (`resources/laws_ingest.job.yml`): parse, split and embed, then sync to Lakebase.
   Uploading the split PDFs stays a manual one-off step.
2. Rebuild everything from an empty schema:

   ```bash
   databricks bundle deploy -t dev -p llmops-course
   databricks bundle run laws_ingest -t dev -p llmops-course
   ```

**Done when:** the job rebuilds all tables and vectors from the PDFs in the volume.

**Status (24 Oct): done.** The job runs parse, split with embeddings, and the Lakebase sync on dev.

## Stage 6: agent with tools and memory (week 3)

Lecture 3 covers tool calling, tools as custom functions or over MCP (UC functions, Genie) and session memory in
Lakebase (`LakebaseMemory`). Week 3 delivered the Genie space and memory (PR #5); the agent itself is built in week 4
as an MLflow `ResponsesAgent`, as in lecture 4 (Stage 7).

| Tool | Connection | Data | Use |
|---|---|---|---|
| `search_laws(query)` | custom Python function | `laws_chunks_synced`, through `LakebasePgVectorManager.hybrid_search` | Find the passages for one part of a question, across all Laws |
| `query_space_<id>`, `poll_response_<id>` | Genie MCP (managed, not an app) | `laws`, `laws_chunks` (described by `7_table_comments`), Laws text hidden | Structured questions: "list the sections of Law 12", "which sections are on page 119" |

- **No Law filter on `search_laws`:** many questions span several Laws (handball on the line is Law 12 for the
  offence and sanction, Law 14 for the penalty), so a wrong filter would hide the right section. In the retrieval
  experiment the filter only helped when it was given the right Law.
- **No `get_law_section` tool (dropped 4 Nov):** hybrid search already returns the relevant section.
- **No custom MCP server:** pgvector search stays a custom function, as in the course (the managed Vector Search MCP
  server can't query pgvector). Custom MCP servers run as apps, which the workspace stops every hour.

**Review with Maria (6 Nov).** The architecture makes sense; whether it works is for the evaluation to show.

- **Orchestration: agreed.** Code always loads history and searches; the model decides whether to search again or
  ask Genie.
- **Follow-up rewrite: agreed.** For long conversations, summarise the history as well (often done, can improve
  answers). Later, not week 4.
- **Genie routing goes in the model's instructions.** The rule "Genie only for structured lookups (which Law covers
  offside, which sections are on a page); a match situation goes to `search_laws` and the model" belongs in the step 5
  system prompt. Blocking Genie in code instead costs an extra model call (classify the question first). Both are
  valid: start with the prompt, keep the Laws text hidden from Genie, and compare with a guardrail if the evaluation
  shows wrong Genie calls.
- **Evaluation:** before deployment, guardrails at runtime and after deployment, as in ML. Evaluate each step from
  the traces, not only the final answer: did the search find the expected Law, did the guardrail pass. 25 rows is a
  good start: add every failure found to the set. No judge alignment (MemAlign/DSPy): with one reviewer it only fits
  the judge to one person.
- **Deployment (week 5):** deploy the agent as a Databricks App rather than a serving endpoint (easier to debug), and
  with low load put the UI and the agent in one app. Check with Victor first: the workspace stops running apps every
  hour.
- **Not now:** a knowledge base distilled from past sessions into a Lakebase table, loaded as context or for similar
  past questions. It would complicate the architecture a lot.
- Not discussed, recommendations stand: the refusal threshold, section chunks until the evaluation says otherwise,
  the service principal as a Postgres superuser (least-privilege grants documented in the PR).

Orchestration (agreed with Maria on 6 Nov): a fixed workflow with one model-directed step.

- **Code-controlled:** load the session's history from Lakebase. If there is history, rewrite the new question
  into a standalone one with the history (one short model call). Always run `search_laws` on that question, so the
  model never answers a Laws question from memory (2 of 5 wrong in `gateway_experiment.html`). Pass the results to
  the model, run the tool loop (at most 4 iterations, down from 6: a question has at most three parts; fallback
  answer at the cap), save the question and the final answer, return it. Tool errors go back to the model as the
  tool result instead of failing the turn.
- **Model decisions:** split a multi-part question (decision, sanction, restart) into one `search_laws` per part
  when the first search doesn't cover every part; ask Genie a structured question; reason over all the results and
  answer.
- **Rewrite, why (added 4 Nov, emailed to Maria):** the search sees only the new message. "He then kicks the ball
  away to delay the restart" after a caution for a reckless tackle finds "delaying the restart" (a caution), not
  "Sending-off offences" (second caution, 12.4 p123–124): missing from the top 15, 10th once rewritten. The rewrite
  gives the search the context; the loop handles reasoning across the two offences. Only the search uses the
  rewrite; the original question is answered and saved. Each rewrite is traced, so evaluation can check it.
- **History:** only user questions and final answers are saved, not tool calls or results. It keeps history small;
  the model fetches tool results again when it needs them. Only the last few turns are loaded.
- **Session access:** memory connects as `sp-deploy-adambuckleyjones-dev`, which can read every session, so rows
  get a `user_id` and loads filter on `user_id` and `session_id` (week 4). Session IDs are random UUIDs from the app,
  never chosen by the client. The course gives every Postgres role `DATABRICKS_SUPERUSER`; least privilege would be
  `SELECT, INSERT` on `session_messages` and `USAGE` on its sequence.
- **System prompt:** answer only from tool results, cite Law, section and page, and say when the Laws don't cover it.
  Call Genie only for structured lookups, never to decide a match situation.
- **Measured in Stage 7:** how often the model searches again and whether it changes accuracy, latency and tokens.
  If it rarely helps, drop the loop and keep a fixed RAG workflow.

Steps:

1. `resources/genie_space.yml`: the Genie space on `laws` and `laws_chunks`, with sample questions and instructions.
   Done (PR #5).
2. `src/referee_ai/memory.py`: `LakebaseMemory` (`session_messages` table) from the course. Test: save two messages
   in one session, read them back from a new instance, a second session stays separate. Done (PR #5):
   `session_memory` job (`notebooks/9_session_memory.py`), run 109832829010746, connected as
   `sp-deploy-adambuckleyjones-dev` through the UC secrets `databricks_client_id` and `databricks_client_secret`.
3. `src/referee_ai/mcp.py`: `ToolInfo`, `create_mcp_tools`, `genie_mcp_url`. Written with 3 unit tests; failed on
   3 Nov (managed MCP servers not enabled), works since 4 Nov after Victor enabled the preview: two tools listed,
   `query_space` answered "Which sections are on page 119?" in 26.6 s with its SQL and rows. Committed in week 4.
4. PR #5, `week3` → `week1`. Done (3 Nov).

**Status (6 Nov): week 3 submitted as PR #5; the orchestration agreed with Maria.** Genie space deployed to dev
(`resources/genie_space.yml`) and asked 5 questions through the Conversation API. The 4 structured ones were right,
with the expected SQL (Law 12: 6 sections; page 119: 12.2, 12.3, 12.4; 12.4: 15 subheadings; sections and first page
per Law). The match situation ("defender handles on the goal line") should have been refused, but Genie searched the
`text` column with `ILIKE` and answered (sending-off, penalty, 12.4 p124): the text instruction alone didn't stop it.
Four paraphrased situations tested whether Genie is good enough as RAG: 2 right (back-pass, wall distance), 2 wrong.
"Keeper holds the ball too long" got an indirect free kick, but it is a corner kick (12.3 p119). "Offside from a
throw-in" was left undecided: Genie picked sections 11.1, 11.2 and 15.1 itself and missed 11.3. Genie guesses
keywords and a Law filter, and takes 19–36 s. Fix: `text` hidden in both tables so situations go to `search_laws`.
Re-asked all 9: the 4 structured answers are unchanged, and the 5 situations are declined (3 with no SQL; 2 point to
the right sections: 12.1 and 12.4 p116/124, 13.2 p131–132). Reproducible as the `genie_space` job
(`notebooks/8_genie_space.py`): run 797227736232012, same results.

## Stage 7: agent, tracing and evaluation (week 4)

**Status (7 Dec): done**, except step 4 (cut) and step 11 (one PR for weeks 4–6). Results: the domain judge scores
2.57 of 3 on 28 rows (2.32 before answering at the model's default effort); the failure write-up is
`docs/failure_investigation.md`; regression rows r26–r28.

Lecture 4 builds the agent as an MLflow `ResponsesAgent` (course `agent.py`), traces it, evaluates it with
`mlflow.genai.evaluate` and LLM judges on `course_ops.gateway.chat`, then logs and registers it. Traces go to the
experiment `/llmops/adambuckleyjones-dev`, which already writes to `llmops_otel_spans` and the other trace tables in
`llmops_dev.adambuckleyjones` (empty on 4 Nov).

**Homework (due Wed 11 Nov):** instrument the agent, configure its trace destination, and show a request with
meaningful spans and version and session metadata; create a small reviewed dataset with a code check and a
domain-specific judge with clear expectations; investigate a failure with a sanitized trace, explain it and add a
regression case; open a PR with the implementation, evaluation findings and intended trace permissions. Logging and
registering the agent (course notebook 4.4) prepares week 5's deployment but isn't required.

**From the lecture 4 slides and the final course code (`origin/lecture4-final`):**
- Trace storage is configured, not assumed: `mlflow.set_experiment(..., trace_location=UnityCatalog(catalog, schema,
  table_prefix="llmops"))`, as in the new course notebook `4.0.uc_traces_setup.py`. The agent's runtime identity needs
  `SELECT, MODIFY` on the 4 trace tables, `SELECT` on the 2 views, and `USE CATALOG`/`USE SCHEMA`.
- Trace metadata: tags `git_sha` and `model_version`; metadata `mlflow.trace.session` and `environment`; and
  `client_request_id`. "Avoid secrets and unnecessary personal data": no `user_id` in traces.
- Traces copy user questions, answers and retrieved text: a second copy of the data, so who can read them matters.
- Searching UC traces with `mlflow.search_traces` needs `MLFLOW_TRACING_SQL_WAREHOUSE_ID`.
- Evaluation starts with a small reviewed set of normal requests and edge cases, includes prior turns where needed,
  and keeps failures as regression cases. `RetrievalGroundedness` reads retriever spans; `make_judge` takes an
  explicit rubric; judges need checking against human reviews before their scores drive decisions.
- The system prompt lives in a file (`system_prompt_file` in `project_config.yml`), so it's versioned in git.

**Eval data: the IFAB FAQs.** Each Law page on theifab.com ends with FAQs: a match situation and IFAB's decision.
A one-off scrape of all 17 pages on 4 Nov loaded them into `ifab_faqs` (code not kept: the FAQs don't change
within an edition): 795 rows, 598 distinct questions (Law 12 alone has 298 rows). 424 questions are on one Law page, 152 on two and 22 on three: about
174 multi-Law questions to test the loop. They aren't in the Laws PDF, so they don't leak into the search corpus.
Answers give the decision and sanction, not section or page, so citations are checked by a judge. IFAB's terms
allow only non-commercial use on their site: the table stays in the dev schema for course evaluation, and no IFAB
text is committed (the repo is public).

**Three checks, with the same scorers throughout** (lecture 4):

| Stage | What | Referee AI |
|---|---|---|
| Before deployment | Score the agent on a fixed dataset before it ships | `mlflow.genai.evaluate` on `referee_eval`; a version is registered only if it passes |
| Runtime guardrails | Checks on every request, in code | Refuse when the Laws have nothing relevant (below); the answer must cite a Law and section |
| After deployment | Score live traffic | The same judges on production traces, in the experiment's monitoring view (Stage 9) |

**Guardrail: no relevant Laws text, no answer (added 4 Nov).** After the rewrite, if the top `hybrid_search` score
is below a threshold, return a fixed refusal ("The Laws of the Game don't cover this…") without calling the model.
The system prompt is the backstop: the model declines when the results don't answer the question. Hybrid scores
aren't calibrated (in-scope questions topped at 0.52–0.66 on 4 Nov, and the raw follow-up scored 0.52 on the wrong
section), so the threshold is set from data, not guessed. A false refusal of a real referee question is worse than a
cautious answer, so the threshold allows about 1–2% false refusals on the FAQs. The top score and the refusal go on
the trace, so evaluation reports the refusal rate and monitoring can alert if it drifts.

Steps:

1. Genie over MCP evidence: commit `mcp.py` and its tests; add a cell to `notebooks/8_genie_space.py` that lists the
   MCP tools and calls `query_space`; rerun `genie_space`.
2. Done (4 Nov): `ifab_faqs` loaded once; the scrape code isn't kept.
3. Done (5 Nov), review pending: `referee_eval`, an MLflow evaluation dataset in UC linked to the dev experiment,
   built by the `eval_dataset` job (`notebooks/11_eval_dataset.py`, run 616118048843959) from the spec in git,
   `data/eval/referee_eval.yml`. The spec is the source of truth: IFAB rows refer to a FAQ by Law and FAQ number (no
   IFAB text in the public repo; the job looks it up in `ifab_faqs`), authored rows hold their own text. Reviews
   (`review_status`, `review_note`) and regression cases go in through PRs; rejected rows stay in the spec but aren't
   built. `src/referee_ai/eval_dataset.py` validates the spec (6 tests). 25 rows by category: 9 single-Law FAQs
   spread across Laws (3 rewritten in referee voice), 5 multi-Law, 3 on 2026/27 changes (8-second goalkeeper,
   countdowns), 2 follow-ups with the earlier turns in `history`, 2 that need more detail ("it depends"), 1
   structured question for Genie, 3 out of scope (one close miss: Premier League suspensions). Records: inputs
   `question`, `history`; expectations `expected_response`, `expected_behaviour`, `expected_laws`; tags `eval_id`,
   `category`, `source`, `review_status`.
4. Memory: a `user_id` column, loads filtered on `user_id` and `session_id`; `9_session_memory.py` checks another
   user can't load the session.
5. Trace setup (`notebooks/12_trace_setup.py` and a job), as in course notebook 4.0: bind the dev experiment to the
   UC trace tables (`llmops` prefix, which already exist) and check the binding; grant `sp-deploy-adambuckleyjones-dev`
   (`databricks_client_id`) `SELECT, MODIFY` on the 4 tables and `SELECT` on the 2 views. It already inherits
   `ALL_PRIVILEGES` on the schema; the explicit grants are the least-privilege set the PR documents.
6. Retrieval check and refusal threshold (`notebooks/13_retrieval_check.py` and a job; search only, no chat model):
   all 598 distinct FAQ questions through `hybrid_search`. Reports the share with an expected Law in the top 5, by Law
   and by single or multi-Law, and the top-score distribution against 20–30 off-topic questions; the threshold
   allows about 1–2% false refusals on the FAQs. Provisional threshold 0.45 (5 Dec): 10 off-topic questions topped at
   0.24–0.42, 10 referee questions at 0.51–0.60.

7. `src/referee_ai/agent.py`: `RefereeAgent(ResponsesAgent)` adapted from the course agent, with the orchestration
   in Stage 6 (agreed 6 Nov) and the refusal guardrail. The Genie routing rule is in the system prompt.
   - Spans: memory load, rewrite, search as a `RETRIEVER` span that returns the chunks (so `RetrievalGroundedness`
     can read them), guardrail (with the top score), model, tools, save.
   - Trace metadata: tags `git_sha`, `model_version`; metadata `mlflow.trace.session`, `environment`;
     `client_request_id`. No `user_id` in traces.
   - System prompt in `prompts/referee.txt` through `system_prompt_file`; `genie_space_id` in `project_config.yml`.
   - `tests/test_agent.py` with a fake model, search and memory: search always runs, the rewrite only with history, a
     refusal below the threshold never calls the model, the iteration cap holds, only the question and answer are
     saved.
8. `notebooks/14_agent.py`: single-part, multi-part, structured (Genie), out-of-scope and follow-up questions,
   traced. One trace is the homework's "request with meaningful spans and version/session metadata".
9. `src/referee_ai/evaluation.py` and `notebooks/15_evaluate.py`: `mlflow.genai.evaluate` on `referee_eval` with
   - a domain judge (`make_judge`) with a written rubric: 3 = decision, sanction, restart and citation all match
     IFAB's answer; 2 = right decision but the sanction, restart or citation is wrong or missing; 1 = wrong decision
     or sanction. For `clarify` rows: says what the answer depends on; for `decline` rows: declines;
   - a code check: the cited Laws include an expected Law, and the agent refuses when, and only when, the row
     expects `decline`;
   - step checks read from the trace (Maria, 6 Nov): the search span returned an expected Law; Genie was called for
     the `genie` row and not for match situations;
   - `Correctness` against IFAB's answer and `RetrievalGroundedness` on the search span.
   Results by category. Check the judge against your review of the dataset: list where you and the judge disagree,
   and fix the rubric by hand (no automatic judge alignment). If time allows, compare a single-search baseline with
   the loop, and the Genie rule in the prompt with a guardrail.
10. Failure investigation (`docs/failure_investigation.md`): pick a failing row (the second-caution follow-up is a
    likely one), find its trace with `mlflow.search_traces`, and export it sanitized (no session id, request id or
    tokens). Explain the failure span by span (rewrite, search ranks, answer), and add a `regression` row to the spec.
11. PR `week4` → `week3`: implementation, evaluation findings by category, the failure investigation, and the
    intended trace permissions (table below). Log and register the agent as in course notebook 4.4 only if time
    allows; otherwise it starts week 5.

**Trace permissions (checked 5 Nov), for the PR:**

| Who | Trace tables and views | Experiment | Intended |
|---|---|---|---|
| You | `ALL_PRIVILEGES` | `CAN_MANAGE` | Owner |
| `sp-deploy-adambuckleyjones-dev` | `ALL_PRIVILEGES` (from the schema) | `CAN_MANAGE` | Writes traces: `SELECT, MODIFY` on tables, `SELECT` on views is enough |
| `sp-monitoring-llmops` | `SELECT` | none | Reads traces for monitoring (week 6) |
| `grp-teachers-llmops` | none | `CAN_READ` | Reviews traces |
| `grp-admins-llmops` | `ALL_PRIVILEGES` (from the catalog) | `CAN_MANAGE` | Course admins; UC doesn't exclude admins |

Traces hold referee questions, answers and retrieved Laws text, a random session id, and no user id, tokens or
credentials.

**Done when:** a traced request shows the spans and metadata above; the evaluation reports results by category with
the domain judge and the code check, and its disagreements with your review; the failure investigation is written
up with a sanitized trace and a regression row; the PR states the trace permissions.

## Later stages

| Stage | Week | Work |
|---|---|---|
| 8 | 5 · 11 Nov | **Done on dev (7 Dec); acc → prd waits on Victor.** The agent and the chat UI in one Databricks App (Maria, 6 Nov), deployed through dev, acc and prd. Homework: deploy as a Databricks App; configure secret and trace permissions; call the app, verify its answer and inspect the MLflow trace; pre-commit and pytest in CI; acc → prd deployment with OIDC and production approval; stop the app when finished; PR with evidence of a successful run. |
| 9 | 6 · 18 Nov | **Done on dev (7 Dec).** `cites_a_law` on every App trace, groundedness on a 10% sample, token cost estimates, a dashboard on the live view, App logs. Homework: generate app traces and inspect them in MLflow; evaluate production traces and prices; a monitoring dashboard from the live view; explore app logs and metrics. |
| Later | | Summarise long conversations; possibly a knowledge base distilled from past sessions (Maria, 6 Nov). |
