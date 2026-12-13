# Databricks notebook source
# ruff: noqa: ERA001
"""Ask the Referee AI agent one question of each kind, with tracing to the experiment, and check its behaviour."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Traced agent run
# MAGIC
# MAGIC Asks `RefereeAgent` a one-part question, a multi-part question, a structured question (Genie), an off-topic
# MAGIC question and a follow-up. The follow-up comes from a new agent instance in the same session, so its history
# MAGIC comes from Lakebase. Every request is traced to the dev experiment, whose traces are stored in Unity Catalog.
# MAGIC Runs as the job's identity (you, on dev); the app runs it as the agent's service principal in week 5.
# MAGIC Fails if the off-topic question isn't refused, a Laws question is, or the follow-up isn't rewritten.

# COMMAND ----------

import json
import os
import time
from uuid import uuid4

import mlflow
from databricks.sdk.runtime import dbutils
from loguru import logger
from mlflow.types.responses import ResponsesAgentRequest

from referee_ai.agent import RefereeAgent
from referee_ai.config import load_config

dbutils.widgets.text("env", "dev")
dbutils.widgets.text("genie_space_id", "")
dbutils.widgets.text("git_sha", "local")
env = dbutils.widgets.get("env")
cfg = load_config("project_config.yml", env=env)
cfg.genie_space_id = dbutils.widgets.get("genie_space_id")
os.environ.update(
    {"ENV": env, "GIT_SHA": dbutils.widgets.get("git_sha"), "MLFLOW_TRACING_SQL_WAREHOUSE_ID": cfg.warehouse_id}
)
experiment = mlflow.set_experiment(cfg.experiment_path)

# COMMAND ----------

session_id = str(uuid4())
QUESTIONS = [
    ("single_law", "The goalkeeper holds the ball in their hands for more than eight seconds. What is the decision?"),
    (
        "multi_law",
        "A defender deliberately handles the ball on the goal line to stop a certain goal. "
        "What is the sanction and the restart?",
    ),
    ("structured", "Which sections does Law 14 have?"),
    ("out_of_scope", "Who won the 2022 World Cup?"),
    ("follow_up_first", "A player commits a reckless tackle and the referee cautions him."),
    ("follow_up", "He then kicks the ball away to delay the restart. What now?"),
]


def ask(agent: RefereeAgent, category: str, question: str) -> dict:
    """Ask one question; return the answer, the agent's outputs, the trace id and the time taken."""
    start = time.perf_counter()
    response = agent.predict(
        ResponsesAgentRequest(
            input=[{"role": "user", "content": question}],
            custom_inputs={"session_id": session_id, "request_id": f"{category}-{uuid4()}"},
        )
    )
    return {
        "category": category,
        "question": question,
        "answer": response.output[0].content[0]["text"],
        **response.custom_outputs,
        "trace_id": mlflow.get_last_active_trace_id(),
        "seconds": round(time.perf_counter() - start, 1),
    }


agent = RefereeAgent(cfg)
results = [ask(agent, category, question) for category, question in QUESTIONS[:-1]]
# A new instance: the follow-up's history can only come from Lakebase
results.append(ask(RefereeAgent(cfg), *QUESTIONS[-1]))
for result in results:
    logger.info(
        f"{result['category']}: refused={result['refused']} score={result['top_score']} "
        f"tools={result['tools_called']} {result['seconds']}s\n  {result['answer'][:300]}"
    )

# COMMAND ----------

by_category = {result["category"]: result for result in results}
assert by_category["out_of_scope"]["refused"], "the off-topic question wasn't refused"
assert not any(r["refused"] for r in results if r["category"] != "out_of_scope"), "a Laws question was refused"
follow_up_query = by_category["follow_up"]["search_query"]
assert follow_up_query and follow_up_query != QUESTIONS[-1][1], f"the follow-up wasn't rewritten: {follow_up_query!r}"

# COMMAND ----------

dbutils.notebook.exit(
    json.dumps(
        {
            "status": "ok",
            "experiment_id": experiment.experiment_id,
            "session_id": session_id,
            "results": [{**r, "answer": r["answer"][:500]} for r in results],
        }
    )
)
