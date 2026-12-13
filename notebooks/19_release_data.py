# Databricks notebook source
# ruff: noqa: ERA001
"""Promote the Laws and IFAB FAQ tables one environment up: dev to acc, acc to prd, as deep clones."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Release data
# MAGIC
# MAGIC The Laws tables are built once per edition in dev, from the PDF in the dev volume. acc and prd don't rebuild
# MAGIC them: each copies the tables from the environment below it with `DEEP CLONE`, at the version read when the
# MAGIC run starts. prd copies acc, so it gets exactly the data acc was evaluated on. A clone is a full, independent
# MAGIC copy: rebuilding dev later doesn't change acc or prd until the next release.
# MAGIC
# MAGIC The run then grants the next environment's service principal read access to the copies. Run in dev once, as
# MAGIC its owner, to grant acc read access to dev, and prd `USE CATALOG` and `USE SCHEMA` on acc, which the acc
# MAGIC service principal can't grant itself. `ifab_faqs` stays inside the course workspace (IFAB allows only
# MAGIC non-commercial use); its text is never committed.

# COMMAND ----------

import json

from databricks.sdk.runtime import dbutils
from loguru import logger
from pyspark.sql import SparkSession

from referee_ai.config import load_config

dbutils.widgets.text("env", "dev")
env = dbutils.widgets.get("env")
cfg = load_config("project_config.yml", env=env)
spark = SparkSession.builder.getOrCreate()

TABLES = ["laws", "laws_chunks", "laws_chunks_fixed", "ifab_faqs"]
SOURCE = {"acc": "dev", "prd": "acc"}
NEXT = {"dev": "acc", "acc": "prd"}

# COMMAND ----------

cloned = {}
if env in SOURCE:
    source = load_config("project_config.yml", env=SOURCE[env])
    for table in TABLES:
        source_table = f"{source.full_schema_name}.{table}"
        version = spark.sql(f"DESCRIBE HISTORY {source_table} LIMIT 1").first()["version"]
        spark.sql(f"""
            CREATE OR REPLACE TABLE {cfg.full_schema_name}.{table}
            DEEP CLONE {source_table} VERSION AS OF {version}
        """)
        cloned[table] = {"source": source_table, "version": version}
        logger.info(f"{table}: cloned {source_table} at version {version}")

# COMMAND ----------

granted = None
if env in NEXT:
    reader = load_config("project_config.yml", env=NEXT[env]).service_principal_id
    if env == "dev":
        acc = load_config("project_config.yml", env="acc")
        prd_reader = load_config("project_config.yml", env="prd").service_principal_id
        spark.sql(f"GRANT USE CATALOG ON CATALOG {cfg.catalog} TO `{reader}`")
        spark.sql(f"GRANT USE SCHEMA ON SCHEMA {cfg.full_schema_name} TO `{reader}`")
        spark.sql(f"GRANT USE CATALOG ON CATALOG {acc.catalog} TO `{prd_reader}`")
        spark.sql(f"GRANT USE SCHEMA ON SCHEMA {acc.full_schema_name} TO `{prd_reader}`")
    for table in TABLES:
        spark.sql(f"GRANT SELECT ON TABLE {cfg.full_schema_name}.{table} TO `{reader}`")
    granted = {"reader": NEXT[env], "tables": TABLES}
    logger.info(f"Granted {NEXT[env]} ({reader}) SELECT on {TABLES}")

# COMMAND ----------

counts = {table: spark.table(f"{cfg.full_schema_name}.{table}").count() for table in TABLES}
dbutils.notebook.exit(json.dumps({"status": "ok", "env": env, "cloned": cloned, "granted": granted, "rows": counts}))
