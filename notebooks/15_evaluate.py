# Databricks notebook source
# ruff: noqa: ERA001
"""Evaluate the agent on referee_eval with the domain judge and the code checks, as in course notebook 4.3."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Evaluation
# MAGIC
# MAGIC Runs `RefereeAgent` on every row of the `referee_eval` dataset (rebuild it with the `eval_dataset` job after
# MAGIC changing the spec) and scores each answer with the `referee_correctness` judge (1–3 rubric) and two code checks:
# MAGIC the expected behaviour and a citation of an expected Law. About 150 gateway calls a run. Results are an MLflow
# MAGIC evaluation run in the dev experiment, with a trace and the scores for each row.

# COMMAND ----------

import json
import os

import mlflow
from databricks.sdk.runtime import dbutils
from loguru import logger

from referee_ai.config import load_config
from referee_ai.evaluation import evaluate_agent

dbutils.widgets.text("env", "dev")
dbutils.widgets.text("genie_space_id", "")
dbutils.widgets.text("git_sha", "local")
env = dbutils.widgets.get("env")
cfg = load_config("project_config.yml", env=env)
cfg.genie_space_id = dbutils.widgets.get("genie_space_id")
os.environ.update(
    {"ENV": env, "GIT_SHA": dbutils.widgets.get("git_sha"), "MLFLOW_TRACING_SQL_WAREHOUSE_ID": cfg.warehouse_id}
)
mlflow.set_experiment(cfg.experiment_path)

# COMMAND ----------

results = evaluate_agent(cfg)
logger.info(f"Evaluation run {results.run_id}: {results.metrics}")

# COMMAND ----------

dbutils.notebook.exit(json.dumps({"status": "ok", "run_id": results.run_id, "metrics": results.metrics}))
