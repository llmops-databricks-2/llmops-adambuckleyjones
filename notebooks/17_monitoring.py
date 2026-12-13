# Databricks notebook source
# ruff: noqa: ERA001
"""Score new App traces (code check on all, groundedness judge on a sample) and refresh the live monitoring view."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Monitor the agent App
# MAGIC
# MAGIC Adapted from course notebooks 6.1 and 6.2. Selects successful App traces (tagged `deployment_name` = the App
# MAGIC name by the App) that don't yet have `cites_a_law` feedback. A stable trace-id hash picks the sample for the
# MAGIC groundedness judge; `cites_a_law` runs on all of them. MLflow writes the feedback on the original traces. Then
# MAGIC the view `referee_monitoring_live` joins span metrics and the latest feedback, one row per App trace. Doesn't
# MAGIC call the App. The judge uses the gateway: about one call per sampled trace.

# COMMAND ----------

import json
import os

import mlflow
from databricks.sdk.runtime import dbutils
from loguru import logger
from pyspark.sql import SparkSession

from referee_ai.config import load_config
from referee_ai.evaluation import cites_a_law, grounded_judge

dbutils.widgets.text("env", "dev")
dbutils.widgets.text("app_name", "referee-adambuckleyjones-dev")
dbutils.widgets.text("llm_sample_rate", "0.1")
env = dbutils.widgets.get("env")
app_name = dbutils.widgets.get("app_name")
llm_sample_rate = float(dbutils.widgets.get("llm_sample_rate"))
if not 0 <= llm_sample_rate <= 1:
    raise ValueError("llm_sample_rate must be between 0 and 1")

cfg = load_config("project_config.yml", env=env)
spark = SparkSession.builder.getOrCreate()
os.environ["MLFLOW_TRACING_SQL_WAREHOUSE_ID"] = cfg.warehouse_id
mlflow.set_tracking_uri("databricks")
mlflow.set_experiment(cfg.experiment_path)
spans = f"`{cfg.catalog}`.`{cfg.schema}`.`llmops_otel_spans`"
annotations = f"`{cfg.catalog}`.`{cfg.schema}`.`llmops_otel_annotations`"

# COMMAND ----------

# MAGIC %md
# MAGIC ## Score new App traces

# COMMAND ----------

candidates = spark.sql(
    f"""
    SELECT root.trace_id, pmod(xxhash64(root.trace_id), 10000) < :sample_threshold AS llm_sample
    FROM {spans} root
    WHERE root.parent_span_id IS NULL
      AND root.status.code IN ('OK', 'STATUS_CODE_OK')
      AND EXISTS (
          SELECT 1 FROM {annotations} tag
          WHERE tag.target_type = 'TRACE' AND tag.target_id = root.trace_id
            AND tag.annotation_type = 'TAG' AND tag.name = 'deployment_name'
            AND try_cast(tag.value AS STRING) = :app_name AND tag.deleted_at IS NULL
      )
      AND NOT EXISTS (
          SELECT 1 FROM {annotations} feedback
          WHERE feedback.target_type = 'TRACE' AND feedback.target_id = root.trace_id
            AND feedback.annotation_type = 'FEEDBACK' AND feedback.name = :scorer_name
            AND feedback.deleted_at IS NULL AND feedback.value IS NOT NULL
            AND coalesce(try_cast(feedback.metadata:['mlflow.valid'] AS BOOLEAN), true)
      )
    ORDER BY root.time ASC, root.trace_id ASC
    """,
    args={"app_name": app_name, "scorer_name": cites_a_law.name, "sample_threshold": int(llm_sample_rate * 10000)},
).collect()

metrics = {}
if candidates:
    traces = [mlflow.get_trace(row.trace_id) for row in candidates]
    if any(trace is None for trace in traces):
        raise RuntimeError("Could not load all selected traces")
    sampled = [trace for row, trace in zip(candidates, traces, strict=True) if row.llm_sample]
    if sampled:
        metrics.update(mlflow.genai.evaluate(data=sampled, scorers=[grounded_judge]).metrics)
    metrics.update(mlflow.genai.evaluate(data=traces, scorers=[cites_a_law]).metrics)
logger.info(f"Scored {len(candidates)} traces, {sum(row.llm_sample for row in candidates)} judged: {metrics}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Live monitoring view
# MAGIC
# MAGIC One row per App trace. Scores are the latest valid feedback: 1 for pass/yes/true, 0 for fail/no/false, `NULL`
# MAGIC when not scored (the judge only runs on the sample). `refused` and `top_score` come from the agent's
# MAGIC `custom_outputs` on the `predict` span (the root span is the AgentServer's `invoke_handler`). Tool calls are
# MAGIC `execute_tool` spans; Genie tools are named `query_space_<id>`. `cost_usd` is the model tokens of the request at
# MAGIC list price; the judge's calls aren't included. `is_complete` is 0 when the root span never arrived (the App was
# MAGIC stopped before the spans were exported). Traces from before token usage was recorded have no cost.

# COMMAND ----------

# List price of the gateway's model, gpt-oss-120b, pay-per-token (databricks.com/product/pricing/foundation-model-serving,
# 7 Dec 2026). USD_PER_DBU is the page's example rate: an estimate, without access to system.billing.list_prices.
DBU_PER_M_INPUT, DBU_PER_M_OUTPUT, USD_PER_DBU = 2.143, 8.571, 0.07

view_name = f"`{cfg.catalog}`.`{cfg.schema}`.`referee_monitoring_live`"
spark.sql(
    f"""
    CREATE OR REPLACE VIEW {view_name} AS
    WITH app_traces AS (
        SELECT DISTINCT target_id AS trace_id
        FROM {annotations}
        WHERE target_type = 'TRACE' AND annotation_type = 'TAG' AND name = 'deployment_name'
          AND try_cast(value AS STRING) = '{app_name}' AND deleted_at IS NULL
    ),
    span_metrics AS (
        SELECT s.trace_id, MIN(s.time) AS request_time,
            (MAX(s.end_time_unix_nano) - MIN(s.start_time_unix_nano)) / 1000000000.0 AS latency_seconds,
            COUNT(*) AS span_count,
            SUM(CASE WHEN s.name = 'call_llm' THEN 1 ELSE 0 END) AS llm_call_count,
            SUM(s.attributes:['mlflow.chat.tokenUsage'].input_tokens::BIGINT) AS input_tokens,
            SUM(s.attributes:['mlflow.chat.tokenUsage'].output_tokens::BIGINT) AS output_tokens,
            SUM(CASE WHEN s.name = 'search_laws' THEN 1 ELSE 0 END) AS search_count,
            MAX(CASE WHEN s.name = 'execute_tool'
                AND s.attributes:['mlflow.spanInputs'].name::STRING LIKE 'query_space%' THEN 1 ELSE 0 END)
                AS called_genie,
            MAX(CASE WHEN s.status.code IN ('ERROR', 'STATUS_CODE_ERROR') THEN 1 ELSE 0 END) AS has_error,
            MAX(CASE WHEN s.parent_span_id IS NULL THEN 1 ELSE 0 END) AS is_complete
        FROM {spans} s INNER JOIN app_traces a ON s.trace_id = a.trace_id
        GROUP BY s.trace_id
    ),
    outputs AS (
        SELECT s.trace_id,
            s.attributes:['mlflow.spanOutputs'].custom_outputs.refused::BOOLEAN AS refused,
            s.attributes:['mlflow.spanOutputs'].custom_outputs.top_score::DOUBLE AS top_score
        FROM {spans} s INNER JOIN app_traces a ON s.trace_id = a.trace_id
        WHERE s.name = 'predict'
    ),
    ranked_feedback AS (
        SELECT target_id AS trace_id, name, lower(try_cast(value AS STRING)) AS score,
            ROW_NUMBER() OVER (
                PARTITION BY target_id, name
                ORDER BY updated_at DESC NULLS LAST, created_at DESC, annotation_id DESC
            ) AS rn
        FROM {annotations}
        WHERE target_type = 'TRACE' AND annotation_type = 'FEEDBACK'
          AND name IN ('cites_a_law', 'retrieval_groundedness') AND deleted_at IS NULL
          AND coalesce(try_cast(metadata:['mlflow.valid'] AS BOOLEAN), true)
    ),
    scores AS (
        SELECT trace_id,
            MAX(CASE WHEN name = 'cites_a_law' THEN
                CASE WHEN score IN ('true', 'pass', 'yes', '"yes"') THEN 1
                     WHEN score IN ('false', 'fail', 'no', '"no"') THEN 0 END END) AS cites_a_law,
            MAX(CASE WHEN name = 'retrieval_groundedness' THEN
                CASE WHEN score IN ('true', 'pass', 'yes', '"yes"') THEN 1
                     WHEN score IN ('false', 'fail', 'no', '"no"') THEN 0 END END) AS grounded
        FROM ranked_feedback WHERE rn = 1 GROUP BY trace_id
    )
    SELECT m.*,
        CASE WHEN m.llm_call_count = 0 AND m.is_complete = 1 THEN 0.0
            ELSE (m.input_tokens * {DBU_PER_M_INPUT} + m.output_tokens * {DBU_PER_M_OUTPUT}) / 1e6 * {USD_PER_DBU}
        END AS cost_usd,
        o.refused, o.top_score, f.cites_a_law, f.grounded
    FROM span_metrics m
    LEFT JOIN outputs o ON m.trace_id = o.trace_id
    LEFT JOIN scores f ON m.trace_id = f.trace_id
    """
)
summary = spark.sql(
    f"""
    SELECT COUNT(*) AS traces, AVG(cites_a_law) AS cites_a_law, AVG(grounded) AS grounded,
        COUNT(grounded) AS judged, AVG(CAST(refused AS INT)) AS refused_rate, AVG(cost_usd) AS cost_per_request_usd,
        percentile(latency_seconds, 0.5) AS latency_p50, percentile(latency_seconds, 0.95) AS latency_p95,
        SUM(has_error) AS errors
    FROM {view_name}
    """
).first()
logger.info(f"{view_name}: {summary.asDict()}")

# COMMAND ----------

dbutils.notebook.exit(json.dumps({"status": "ok", "scored": len(candidates), "view": view_name, **summary.asDict()}))
