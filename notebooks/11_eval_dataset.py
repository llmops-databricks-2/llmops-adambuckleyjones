# Databricks notebook source
# ruff: noqa: ERA001
"""Build the referee_eval MLflow evaluation dataset from data/eval/referee_eval.yml and the ifab_faqs table."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Evaluation dataset
# MAGIC
# MAGIC The spec in `data/eval/referee_eval.yml` is the source of truth: rows are reviewed and added there, in git.
# MAGIC IFAB rows only refer to a FAQ, so their question and answer are looked up in `ifab_faqs` here. The dataset is
# MAGIC rebuilt from scratch on each run, so it always matches the spec, and is linked to the project experiment.

# COMMAND ----------

import json
from collections import Counter
from pathlib import Path

import mlflow
from databricks.sdk.runtime import dbutils
from loguru import logger
from mlflow.genai.datasets import create_dataset, delete_dataset
from pyspark.sql import SparkSession

from referee_ai.config import load_config
from referee_ai.eval_dataset import build_records, ifab_keys, load_spec

dbutils.widgets.text("env", "dev")
cfg = load_config("project_config.yml", env=dbutils.widgets.get("env"))
spark = SparkSession.builder.getOrCreate()
experiment = mlflow.set_experiment(cfg.experiment_path)
name = f"{cfg.catalog}.{cfg.schema}.referee_eval"

SPEC = Path("data/eval/referee_eval.yml")
spec_path = next(base / SPEC for base in [Path.cwd(), *Path.cwd().parents] if (base / SPEC).exists())
rows = load_spec(spec_path)

# COMMAND ----------

keys = ifab_keys(rows)
faq_rows = spark.sql(
    f"""
    WITH laws_per_question AS (
      SELECT question, collect_set(law_number) AS laws FROM {cfg.catalog}.{cfg.schema}.ifab_faqs GROUP BY question
    )
    SELECT f.law_number, f.faq_number, f.question, f.answer, l.laws
    FROM {cfg.catalog}.{cfg.schema}.ifab_faqs f JOIN laws_per_question l USING (question)
    """
).collect()
faqs = {
    (r.law_number, r.faq_number): {"question": r.question, "answer": r.answer, "laws": r.laws}
    for r in faq_rows
    if (r.law_number, r.faq_number) in keys
}
records = build_records(rows, faqs)

# COMMAND ----------

if spark.catalog.tableExists(name):
    delete_dataset(name=name)
dataset = create_dataset(name=name, experiment_id=experiment.experiment_id)
dataset.merge_records(records)

built = dataset.to_df()
per_category = Counter(record["tags"]["category"] for record in records)
logger.info(f"{len(built)} records in {name}: {dict(per_category)}")
assert len(built) == len(records), f"{len(records)} records merged but {len(built)} in the dataset"

# COMMAND ----------

dbutils.notebook.exit(
    json.dumps(
        {
            "status": "ok",
            "dataset": name,
            "experiment_id": experiment.experiment_id,
            "records": len(built),
            "per_category": dict(per_category),
            "pending_review": sum(record["tags"]["review_status"] == "pending" for record in records),
        }
    )
)
