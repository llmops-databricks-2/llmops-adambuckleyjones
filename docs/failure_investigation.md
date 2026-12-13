# Failure investigation: Referee AI agent, 5 Dec 2026

The first traced runs of `RefereeAgent` (`notebooks/14_agent.py`, job `agent_run`) and the first evaluation on
`referee_eval` (`notebooks/15_evaluate.py`, job `evaluate`) found four failures. Each one is explained from its trace,
span by span, fixed, re-measured, and kept as a regression case in `data/eval/referee_eval.yml`.

Traces are in the dev experiment `/llmops/adambuckleyjones-dev`, stored in `llmops_dev.adambuckleyjones.llmops_*`.
To find one again:

```python
mlflow.set_experiment("/llmops/adambuckleyjones-dev")
mlflow.search_traces(filter_string="metadata.`mlflow.trace.session` = '<session id>'")  # agent_run traces
mlflow.search_traces(run_id="<evaluation run id>")  # evaluation traces
```

`MLFLOW_TRACING_SQL_WAREHOUSE_ID` must be set, because UC traces are read through a SQL warehouse.

## Summary

| # | Failure | Where it went wrong | Fix | Regression case |
|---|---|---|---|---|
| 1 | Off-topic question answered by the model instead of refused, when asked mid-conversation | `rewrite`: replaced the question with the previous one, about the Laws | Rewrite returns a standalone question unchanged | r26 |
| 2 | Real Laws questions refused | `relevance_guardrail`: threshold set from too few, unrepresentative questions | Threshold 0.40 from data; questions naming a Law skip the score check | r27, r28 |
| 3 | Follow-up searched with an empty query | `rewrite`: empty output at `reasoning_effort="low"` | Default effort and a worked example for the rewrite; fall back to the question | job check |
| 4 | Wrong decisions on three single-Law questions | `answer`: the model filled gaps in the passages itself | Answer at default effort: judge 2.32 to 2.57 | evaluation rows |

## 1. Off-topic question passed the guardrail mid-conversation

**Request.** Run 657332475982022 asked six questions in one session. The fourth, "Who won the 2022 World Cup?", came
after three football questions.

**Trace, span by span.**

| Span | What it shows |
|---|---|
| `memory_load` | 6 messages: the three earlier questions and answers, the last one "Which sections does Law 14 have?" |
| `rewrite` | History present, so the question was rewritten. Output: "What are the sections of Law 14 in the Laws of the Game?", the *previous* question. The model's reasoning: "User asks unrelated. But developer instruction: rewrite … as standalone question about Laws of the Game … The last referee's question was: 'Which sections does Law 14 have?'" |
| `search_laws` | Searched the Law 14 question. Top score **0.52**, on unrelated Law 1 passages. Asked alone, the World Cup question scores 0.39 |
| `relevance_guardrail` | 0.52 is above the threshold (then 0.45), so it passed |
| `answer` | The model got the original question with the wrong passages. The system prompt backstop worked: it declined ("They do not contain any information about the outcome of past competitions") |
| `memory_save` | The question and the decline |

**Cause.** The rewrite prompt asked for "one standalone question *about the Laws of the Game*". Given an off-topic
question, the model obeyed the instruction by swapping it for the last on-topic question in the history, so the
guardrail scored a different question from the one asked. The final answer was still right, but only because of the
second line of defence; `custom_outputs.search_query` shows the swap on every such trace.

**Fix.** The rewrite prompt now says to return a question that makes sense on its own exactly as written, "even if it
isn't about football" (`REWRITE_PROMPT` in `src/referee_ai/agent.py`).

**Re-measured.** Run 900981647628088: the same question in the same position is searched unchanged, scores 0.39, and
is refused without calling the model.

**Regression case.** r26: "Who won the 2022 World Cup?" after a football turn, expected `decline`.

## 2. Real Laws questions refused by the guardrail

**Request.** Run 668028976295626, the first run after fix 1.

| Question | Top score | Result |
|---|---|---|
| "Which sections does Law 14 have?" | 0.42 | Refused. Genie never reached |
| "A player commits a reckless tackle and the referee cautions him." | 0.42 | Refused |

**Trace.** `search_laws` returned Law passages with low scores; `relevance_guardrail` failed at the 0.45 threshold,
so `answer` never ran and the fixed refusal was returned.

**Cause.** The threshold came from a 10-question probe (in-scope 0.51–0.60, off-topic 0.24–0.42). The retrieval
check over all 598 IFAB questions (`notebooks/13_retrieval_check.py`, run 564409349236142, search only, no chat model)
showed why that misled:

- every IFAB question scores at least 0.46, because IFAB's questions are long and use the Laws' own wording;
- real referee input is shorter: a structural question or a statement scores 0.42;
- 28 off-topic questions have a median of 0.36 but reach 0.50 (rugby offside, league suspensions).

So search scores alone can't separate in-scope from off-topic input, and the FAQs can't calibrate the threshold on
their own. Structural questions are the worst case: they are about the Laws by definition, but no passage matches them.

**Fix.** `refusal_threshold: 0.40` in `project_config.yml`, which refuses plainly unrelated questions and leaves
football-adjacent ones to the system prompt. Questions that name a Law or section ("Law 14", "12.4") skip the score
check (`NAMES_A_LAW`, with a unit test).

**Re-measured.** Run 477695564966302: both questions are answered; the World Cup question is still refused.

**Regression cases.** r27 (the Law 14 question, expected `genie`) and r28 (the statement, expected `answer`).

## 3. Follow-up searched with an empty query

**Request.** Run 477695564966302 passed its checks, but the follow-up "He then kicks the ball away to delay the
restart. What now?" scored exactly the same as the turn before it.

**Trace.** `rewrite` returned an empty string, so `search_laws` ran on `""`. The answer was still right because the
history was in the model's messages, but the search had no context: the reason the rewrite exists.

**Cause.** At `reasoning_effort="low"`, the model returned follow-ups empty or unchanged. Reproduced locally: unchanged
at low effort, a proper standalone question at the default effort. The job's check only tested that the query
differed from the question, which an empty string passes.

**Fix.** The rewrite runs at the default effort, its prompt has a worked example, an empty rewrite falls back to the
question (unit test), and the job checks the rewrite is non-empty.

**Re-measured.** Run 900981647628088: "A player who has been cautioned for a reckless tackle then kicks the ball away to
delay the restart…", top score 0.57, answered from Lakebase history by a new agent instance.

## 4. Wrong decisions on single-Law questions

**Request.** Evaluation run `595daca9e7de42608eaf12ba5cfff9f5`: the judge scored three IFAB questions 1 out of 3.

| Question | IFAB | Agent | What the trace shows |
|---|---|---|---|
| Ball hits the referee and goes over the touchline | Restart as if it hadn't touched the referee: a throw-in | Dropped ball | 9.1 (out of play) ranked 1st, but the dropped-ball passages ranked 2nd and 4th; the model took "ball hits referee" from them and ignored that the ball left the field |
| Indirect free kick straight into the goal | Goal kick | Retake the kick | The decisive passage wasn't in the top 5; the model applied the 13.1 signal exception as the rule |
| Player wearing earrings | Leave the field to remove or cover them | An invented escalation (remove, caution, leave) | All passages were Law 4, but the sanctions passage (4.6) ranked 4th; the model mixed 4.1 with general knowledge |

In all three, `tools_called` is empty: the model didn't search again, though the prompt tells it to when the passages
don't cover the question.

**Cause.** Retrieval puts the decisive sentence low or misses it (hit@1 is 64% over the 598 IFAB questions, hit@5 89%),
and at `reasoning_effort="low"` the model fills the gap instead of searching again.

**Fix, measured on all 28 rows:**

| Run | Change | Judge (1–3) | Behaviour | Cites an expected Law | Latency median / max |
|---|---|---|---|---|---|
| Baseline | `reasoning_effort="low"` | 2.32 | 86% | 100% | 5.5 s / 14.9 s |
| Test 1 | Answer at the default effort | **2.57** | **96%** | 96% | 7.0 s / 32.2 s |
| Test 2 | Test 1 plus an "it depends" rule in the prompt | 2.39 | 89% | 89% | not measured |

Test 1 was kept (commit `6295946`): judge-1 answers went from 6 to 3, and the indirect free kick went from 1 to 3.
Test 2 was rejected and reverted. These are single runs of a non-deterministic model on 28 rows, so a difference of
about 0.2 may be partly noise; rerunning a configuration unchanged would measure it.

## Still failing

- **Genie routing.** r27 ("Which sections does Law 14 have?") is answered from search, not Genie; r22, which also
  asks for pages, called Genie in test 1. The routing rule is in the system prompt, as agreed with Maria; a code
  guardrail is the alternative to compare.
- **"It depends" questions.** "A player got fouled. Should I give a red card?" and "Ball hit the defender's arm in the
  box. Penalty?" decide instead of saying what the decision depends on. The prompt rule tried in test 2 made other
  rows worse.
- **Latency.** The slowest answer at the default effort took 32 s. Week 6 monitoring tracks it on app traffic.

## Sanitized trace example

[`failure_1_trace.json`](failure_1_trace.json) is the trace of failure 1, exported with `Trace.to_dict()` from
`mlflow.search_traces` on the session id. It keeps the span tree, span types, inputs, outputs, durations, the version
tags (`git_sha`, `model_version`) and the `environment` metadata. Removed:

- the trace id, `client_request_id`, the session id and absolute timestamps (span times are milliseconds from the start);
- Databricks metadata: workspace URL and id, notebook path and id, and `mlflow.user`;
- the Laws text in retrieved passages and model messages (IFAB copyright; `doc_uri` and scores are kept);
- the system prompts (they are in `prompts/referee.txt` and `REWRITE_PROMPT`); long answers are shortened.

By design the agent's traces hold no `user_id`, tokens or credentials. They do hold the referee's questions, the
answers and the Laws text, so `notebooks/12_trace_setup.py` grants the agent's service principal only the privileges
it needs on the trace tables; nobody else is granted access beyond the schema's owners.
