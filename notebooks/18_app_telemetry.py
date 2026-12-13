# Databricks notebook source
# ruff: noqa: ERA001
"""Summarise the App's exported telemetry: log volume, errors, HTTP access lines, metrics and spans."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Inspect the App's telemetry
# MAGIC
# MAGIC Adapted from course notebook 6.4. The App exports its own OpenTelemetry to `app_otel_logs`, `app_otel_metrics`
# MAGIC and `app_otel_spans` (`telemetry_export_destinations` in `resources/agent_app.yml`). These are separate from the
# MAGIC MLflow trace tables `llmops_otel_*`. Read-only queries. Logs can hold user ids: this notebook logs counts and
# MAGIC parsed fields, not raw HTTP lines or auth attributes.

# COMMAND ----------

import json

from databricks.sdk.runtime import dbutils
from loguru import logger
from pyspark.sql import SparkSession

from referee_ai.config import load_config

dbutils.widgets.text("env", "dev")
dbutils.widgets.text("app_name", "referee-adambuckleyjones-dev")
env = dbutils.widgets.get("env")
app_name = dbutils.widgets.get("app_name")

cfg = load_config("project_config.yml", env=env)
spark = SparkSession.builder.getOrCreate()
logs = f"`{cfg.catalog}`.`{cfg.schema}`.`app_otel_logs`"
metrics = f"`{cfg.catalog}`.`{cfg.schema}`.`app_otel_metrics`"
spans = f"`{cfg.catalog}`.`{cfg.schema}`.`app_otel_spans`"
params = {"app_name": app_name}


def rows(query: str) -> list[dict]:
    """Run a parameterised query and return plain dicts."""
    return [row.asDict() for row in spark.sql(query, args=params).collect()]


# COMMAND ----------

# MAGIC %md
# MAGIC ## Log volume by source and severity
# MAGIC
# MAGIC `attributes['app.log_source']` is BUILD (deployment and `uv` output), SYSTEM (runtime), APP (stdout/stderr) or
# MAGIC HTTP (proxy access lines). Auth events have no service name, so they are counted separately by App id.

# COMMAND ----------

volume = rows(
    f"""
    SELECT coalesce(attributes:['app.log_source']::STRING, 'NONE') AS source, severity_text, COUNT(*) AS lines
    FROM {logs} WHERE service_name = :app_name
    GROUP BY ALL ORDER BY source, severity_text
    """
)
logger.info(f"Log volume: {volume}")

span = rows(
    f"""
    SELECT COUNT(*) AS lines, MIN(time) AS first, MAX(time) AS last,
        COUNT(DISTINCT nullif(attributes:['app.deployment_id']::STRING, '')) AS deployments,
        COUNT_IF(body::STRING LIKE '%Starting Databricks Apps runtime%') AS runtime_starts,
        COUNT_IF(body::STRING LIKE '%Started server process%') AS server_starts
    FROM {logs} WHERE service_name = :app_name
    """
)[0]
logger.info(f"Time range and deployments: {span}")

auth = rows(
    f"""
    SELECT attributes:['app.auth.outcome']::STRING AS outcome, attributes:['app.auth.reason']::STRING AS reason,
        COUNT(*) AS events
    FROM {logs}
    WHERE attributes:['event.name']::STRING = 'app.auth'
      AND resource.attributes:['app.name']::STRING = :app_name
    GROUP BY ALL
    """
)
logger.info(f"Auth events: {auth}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Errors and warnings
# MAGIC
# MAGIC Severity comes from the line prefix; loguru lines from the agent arrive as `UNKNOWN`, so the body is searched too.

# COMMAND ----------

problems = rows(
    f"""
    SELECT attributes:['app.log_source']::STRING AS source, left(body::STRING, 200) AS message, COUNT(*) AS lines,
        MIN(time) AS first, MAX(time) AS last
    FROM {logs}
    WHERE service_name = :app_name
      AND (upper(severity_text) IN ('ERROR', 'FATAL', 'WARN', 'WARNING')
           OR body::STRING RLIKE '(?i)\\\\b(error|warning|exception|traceback)\\\\b')
    GROUP BY ALL ORDER BY lines DESC
    """
)
logger.info(f"Errors and warnings: {problems}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## HTTP access lines
# MAGIC
# MAGIC The proxy (HTTP source) and uvicorn (APP source) both log each request that reaches the App: count one of them,
# MAGIC not both. Uvicorn also logs the platform's `HEAD /` readiness probe from `127.0.0.1`, which the proxy doesn't see.

# COMMAND ----------

http = rows(
    f"""
    WITH access AS (
        SELECT attributes:['app.log_source']::STRING AS source,
            regexp_extract(body::STRING, '"([A-Z]+) (\\\\S+) HTTP/[0-9.]+"', 1) AS method,
            regexp_extract(body::STRING, '"([A-Z]+) (\\\\S+) HTTP/[0-9.]+"', 2) AS path,
            regexp_extract(body::STRING, 'HTTP/[0-9.]+" ([0-9]{{3}})', 1) AS status
        FROM {logs}
        WHERE service_name = :app_name AND attributes:['app.log_source']::STRING IN ('HTTP', 'APP')
    )
    SELECT source, method, path, status, COUNT(*) AS requests
    FROM access WHERE method != ''
    GROUP BY ALL ORDER BY source, requests DESC
    """
)
logger.info(f"HTTP access lines: {http}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Metrics and spans
# MAGIC
# MAGIC Without app-side instrumentation (the course's `http_metrics.py` middleware) nothing writes here.

# COMMAND ----------

metric_names = rows(
    f"""
    SELECT name, metric_type, COUNT(*) AS points, MIN(time) AS first, MAX(time) AS last
    FROM {metrics} WHERE service_name = :app_name
    GROUP BY ALL ORDER BY points DESC
    """
)
span_count = rows(f"SELECT COUNT(*) AS spans FROM {spans} WHERE service_name = :app_name")[0]["spans"]
logger.info(f"Metrics: {metric_names}; spans: {span_count}")

# COMMAND ----------


def total(items: list[dict], **match: str) -> int:
    """Sum `lines`/`requests` over rows whose fields equal `match`."""
    return sum(r.get("lines", r.get("requests", 0)) for r in items if all(r[k] == v for k, v in match.items()))


dbutils.notebook.exit(
    json.dumps(
        {
            "status": "ok",
            "log_lines": span["lines"],
            "first": str(span["first"]),
            "last": str(span["last"]),
            "deployments": span["deployments"],
            "runtime_starts": span["runtime_starts"],
            "server_starts": span["server_starts"],
            "lines_by_source": {s: total(volume, source=s) for s in sorted({r["source"] for r in volume})},
            "error_lines": total(volume, severity_text="ERROR"),
            "problem_messages": [{"message": p["message"], "lines": p["lines"]} for p in problems],
            "auth_events": sum(a["events"] for a in auth),
            "http_requests": {
                f"{h['method']} {h['path']} {h['status']}": h["requests"] for h in http if h["source"] == "HTTP"
            },
            "app_access_lines": {
                f"{h['method']} {h['path']} {h['status']}": h["requests"] for h in http if h["source"] == "APP"
            },
            "metric_names": [m["name"] for m in metric_names],
            "metric_points": sum(m["points"] for m in metric_names),
            "spans": span_count,
        }
    )
)
