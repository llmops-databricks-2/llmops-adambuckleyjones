# Databricks notebook source
# ruff: noqa: ERA001
"""Deploy the Referee AI App from the uploaded source, ask it one question, and stop it."""

# COMMAND ----------

# MAGIC %md
# MAGIC # Call the agent App
# MAGIC
# MAGIC Adapted from course notebook 5.1. Grants the App's own service principal `READ SECRET` on the two UC credential
# MAGIC secrets (all it needs: the agent runs as `sp-deploy-adambuckleyjones-<env>`), starts the App, deploys the source
# MAGIC that `bundle deploy` uploaded, and calls `/responses` with an OAuth token for the App. Stops the App even if a
# MAGIC step fails. Fails if the answer is empty or refused. Run `bundle deploy` first: the App and its service principal
# MAGIC exist only after it.

# COMMAND ----------

import json
import time
from urllib.parse import quote
from uuid import uuid4

import requests
from databricks.sdk import WorkspaceClient
from databricks.sdk.runtime import dbutils
from databricks.sdk.service.apps import AppDeployment, ComputeState, EnvVar
from loguru import logger
from openai import OpenAI

from referee_ai.config import load_config

dbutils.widgets.text("env", "dev")
dbutils.widgets.text("app_name", "referee-adambuckleyjones-dev")
dbutils.widgets.text("source_code_path", "")
dbutils.widgets.text("genie_space_id", "")
dbutils.widgets.text("git_sha", "local")
dbutils.widgets.text(
    "question", "A defender deliberately handles the ball on the goal line to stop a goal. What is the decision?"
)
dbutils.widgets.text("request_count", "0")
env = dbutils.widgets.get("env")
app_name = dbutils.widgets.get("app_name")
cfg = load_config("project_config.yml", env=env)
w = WorkspaceClient()

app = w.apps.get(name=app_name)
logger.info(f"App {app.name} at {app.url}, compute {app.compute_status.state}, runs as {app.service_principal_name}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Grant the App's service principal the credential secrets
# MAGIC
# MAGIC Safe to repeat. Uses the REST API because `READ_SECRET` isn't in the SDK's `Privilege` enum yet (course note).
# MAGIC The job's identity (you, on dev) must be allowed to grant on the catalog, schema and secrets.

# COMMAND ----------

grants = [
    ("catalog", cfg.catalog, "USE_CATALOG"),
    ("schema", cfg.full_schema_name, "USE_SCHEMA"),
    ("secret", f"{cfg.full_schema_name}.databricks_client_id", "READ_SECRET"),
    ("secret", f"{cfg.full_schema_name}.databricks_client_secret", "READ_SECRET"),
]
for securable_type, full_name, privilege in grants:
    w.api_client.do(
        "PATCH",
        f"/api/2.1/unity-catalog/permissions/{securable_type}/{quote(full_name, safe='')}",
        body={"changes": [{"principal": app.service_principal_client_id, "add": [privilege]}]},
    )
logger.info(f"Granted {app.service_principal_name}: {grants}")

# COMMAND ----------

# MAGIC %md
# MAGIC ## Deploy, call and stop
# MAGIC
# MAGIC A stopped App refuses a deployment, so it is started first; starting resumes the previous deployment, which must
# MAGIC finish before the new one. The command and env match `resources/agent_app.yml`: the SDK doesn't read the bundle.
# MAGIC
# MAGIC Apps don't accept a PAT. The notebook's runtime token is exchanged for an OAuth token scoped to this App (a PAT
# MAGIC from `w.tokens.create` is rejected by the exchange). The caller is the job's identity; the agent still reaches
# MAGIC Gateway, Lakebase, Genie and the traces as its service principal. The `x-mlflow-return-trace-id` header makes
# MAGIC the server return the trace id.

# COMMAND ----------

source_code_path = dbutils.widgets.get("source_code_path")
genie_space_id = dbutils.widgets.get("genie_space_id")
if not source_code_path or not genie_space_id:
    raise ValueError("Set the source_code_path and genie_space_id widgets (the job passes both)")
session_id, request_id = str(uuid4()), f"app-invoke-{uuid4()}"
question = dbutils.widgets.get("question")

try:
    if app.compute_status.state == ComputeState.STOPPED:
        w.apps.start_and_wait(name=app_name)
    app = w.apps.get(name=app_name)
    if app.pending_deployment:
        w.apps.wait_get_deployment_app_succeeded(app_name=app_name, deployment_id=app.pending_deployment.deployment_id)
    deployment = w.apps.deploy_and_wait(
        app_name=app_name,
        app_deployment=AppDeployment(
            source_code_path=source_code_path,
            command=["uv", "run", "--no-dev", "start-server"],
            env_vars=[
                EnvVar(name="ENV", value=env),
                EnvVar(name="GENIE_SPACE_ID", value=genie_space_id),
                EnvVar(name="GIT_SHA", value=dbutils.widgets.get("git_sha")),
            ],
        ),
    )
    logger.info(f"Deployment {deployment.deployment_id}: {deployment.status.state}")

    notebook_token = w.config.authenticate()["Authorization"].removeprefix("Bearer ")
    token_response = requests.post(
        f"{w.config.host}/oidc/v1/token",
        data={
            "grant_type": "urn:ietf:params:oauth:grant-type:token-exchange",
            "subject_token": notebook_token,
            "subject_token_type": "urn:databricks:params:oauth:token-type:personal-access-token",
            "requested_token_type": "urn:ietf:params:oauth:token-type:access_token",
            "scope": "all-apis",
            "audience": app.oauth2_app_client_id,
        },
        timeout=30,
    )
    token_response.raise_for_status()

    app_token = token_response.json()["access_token"]
    chat_page = requests.get(app.url, headers={"Authorization": f"Bearer {app_token}"}, timeout=30)
    chat_page.raise_for_status()
    assert "<title>Referee AI</title>" in chat_page.text, "GET / didn't serve the chat page"

    client = OpenAI(api_key=app_token, base_url=app.url)
    response = client.responses.create(
        model=f"apps/{app_name}",
        input=[{"role": "user", "content": question}],
        extra_headers={"x-mlflow-return-trace-id": "true"},
        extra_body={"custom_inputs": {"session_id": session_id, "request_id": request_id}},
    )

    # Course notebook 6.0: monitoring traffic, one session per question. Includes a structured lookup and an
    # off-topic question, so the dashboard shows Genie calls and refusals.
    monitoring_questions = [
        "A player takes off their shirt to celebrate a goal. What is the sanction?",
        "The goalkeeper handles a deliberate back-pass from a teammate's kick. What is the restart?",
        "An attacker in an offside position blocks the goalkeeper's view as a shot goes in. Goal or not?",
        "A substitute enters the field without permission and stops a goal. What is the decision?",
        "Can a goal be scored directly from a throw-in?",
        "The ball bursts as it crosses the goal line. Is it a goal?",
        "A player is bleeding. Can they stay on the field?",
        "During a penalty kick the kicker feints after completing the run-up. What now?",
        "Which sections does Law 11 have?",
        "Who won the 2022 World Cup?",
    ]
    request_count = int(dbutils.widgets.get("request_count"))
    monitoring = []
    for monitoring_question in monitoring_questions[:request_count]:
        result = client.responses.create(
            model=f"apps/{app_name}",
            input=[{"role": "user", "content": monitoring_question}],
            extra_headers={"x-mlflow-return-trace-id": "true"},
            extra_body={
                "custom_inputs": {"session_id": f"monitoring-{uuid4()}", "request_id": f"monitoring-{uuid4()}"}
            },
        )
        monitoring.append({"question": monitoring_question, **(result.model_extra or {}).get("custom_outputs", {})})
    logger.info(f"Sent {len(monitoring)} monitoring requests: {monitoring}")
finally:
    # MLflow exports spans in the background: stopping at once lost the last request's root spans (7 Dec)
    time.sleep(30)
    w.apps.stop_and_wait(name=app_name)
    logger.info(f"Stopped {app_name}")

answer = response.output_text
custom_outputs = (response.model_extra or {}).get("custom_outputs", {})
trace_id = (response.metadata or {}).get("trace_id")
logger.info(f"Trace {trace_id}, request {request_id}, outputs {custom_outputs}\n{answer}")

assert answer, "the App returned an empty answer"
assert not custom_outputs.get("refused"), "the App refused a Laws question"

# COMMAND ----------

dbutils.notebook.exit(
    json.dumps(
        {
            "status": "ok",
            "app": app_name,
            "deployment_id": deployment.deployment_id,
            "question": question,
            "answer": answer[:1000],
            "custom_outputs": custom_outputs,
            "trace_id": trace_id,
            "request_id": request_id,
            "session_id": session_id,
            "monitoring": monitoring,
        }
    )
)
