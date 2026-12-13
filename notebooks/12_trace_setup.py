# Databricks notebook source
# ruff: noqa: ERA001
"""Bind the experiment's traces to Unity Catalog and grant the service principal least-privilege access to them."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Trace setup
# MAGIC
# MAGIC Adapted from course notebook 4.0. The experiment is the UI entry point; its traces are stored in Unity Catalog
# MAGIC tables with the `llmops` prefix in the project schema. Fails if the experiment is bound elsewhere. Then grants
# MAGIC the service principal the agent runs as `SELECT, MODIFY` on the trace tables and `SELECT` on the views, and
# MAGIC reports the grants.

# COMMAND ----------

import json
import os

import mlflow
from databricks.sdk import WorkspaceClient
from databricks.sdk.runtime import dbutils
from databricks.sdk.service.catalog import TableType
from loguru import logger
from mlflow.entities.trace_location import UnityCatalog
from pyspark.sql import SparkSession

from referee_ai.config import load_config

dbutils.widgets.text("env", "dev")
cfg = load_config("project_config.yml", env=dbutils.widgets.get("env"))
spark = SparkSession.builder.getOrCreate()
os.environ["MLFLOW_TRACING_SQL_WAREHOUSE_ID"] = cfg.warehouse_id

# COMMAND ----------

wanted = (cfg.catalog, cfg.schema, "llmops")
existing = mlflow.get_experiment_by_name(cfg.experiment_path)
if existing is None:
    experiment = mlflow.set_experiment(
        experiment_name=cfg.experiment_path,
        trace_location=UnityCatalog(catalog_name=cfg.catalog, schema_name=cfg.schema, table_prefix="llmops"),
    )
else:
    location = existing.trace_location
    bound = (
        (location.catalog_name, location.schema_name, location.table_prefix)
        if isinstance(location, UnityCatalog)
        else None
    )
    if bound != wanted:
        raise ValueError(f"{cfg.experiment_path} stores traces in {bound}, not {wanted}")
    experiment = mlflow.set_experiment(experiment_id=existing.experiment_id)

spans_table = experiment.trace_location.full_otel_spans_table_name
logger.info(f"{experiment.name} (id={experiment.experiment_id}) writes spans to {spans_table}")

# COMMAND ----------

principal = dbutils.secrets.get(catalog=cfg.catalog, schema=cfg.schema, key="databricks_client_id")
granted = {}
for table in WorkspaceClient().tables.list(catalog_name=cfg.catalog, schema_name=cfg.schema):
    if table.name.startswith("llmops_"):
        privileges = "SELECT" if table.table_type == TableType.VIEW else "SELECT, MODIFY"
        spark.sql(f"GRANT {privileges} ON TABLE {cfg.catalog}.{cfg.schema}.`{table.name}` TO `{principal}`")
        granted[table.name] = privileges
logger.info(f"Granted {principal}: {granted}")
assert len(granted) == 6, f"expected 4 trace tables and 2 views, found {sorted(granted)}"

# COMMAND ----------

dbutils.notebook.exit(
    json.dumps(
        {
            "status": "ok",
            "experiment": experiment.name,
            "experiment_id": experiment.experiment_id,
            "spans_table": spans_table,
            "granted_to": principal,
            "grants": granted,
        }
    )
)
