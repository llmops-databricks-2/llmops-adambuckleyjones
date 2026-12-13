# ruff: noqa: E402
"""MLflow AgentServer handlers: RefereeAgent behind the Responses API, running as the agent's service principal.

Credentials are switched before MLflow and the agent are imported, so the order of the imports matters. ENV selects
the environment in project_config.yml; GENIE_SPACE_ID, when set, adds the Genie tools.
"""

import os
from collections.abc import Generator

from agent_server.auth import setup_auth
from referee_ai.config import get_env, load_config

cfg = load_config("project_config.yml", env=get_env())
setup_auth(cfg)
cfg.genie_space_id = os.getenv("GENIE_SPACE_ID") or None
# Traces live in Unity Catalog tables, which MLflow reaches through a SQL warehouse
os.environ.setdefault("MLFLOW_TRACING_SQL_WAREHOUSE_ID", cfg.warehouse_id)

import mlflow
from mlflow.genai.agent_server import invoke, stream
from mlflow.types.responses import ResponsesAgentRequest, ResponsesAgentResponse, ResponsesAgentStreamEvent

from referee_ai.agent import RefereeAgent

mlflow.set_tracking_uri("databricks")
mlflow.set_experiment(cfg.experiment_path)

agent = RefereeAgent(cfg)


@invoke()
def invoke_handler(request: ResponsesAgentRequest) -> ResponsesAgentResponse:
    """Answer a non-streaming Responses API request."""
    return agent.predict(request)


@stream()
def stream_handler(request: ResponsesAgentRequest) -> Generator[ResponsesAgentStreamEvent, None, None]:
    """Answer a streaming request with the whole answer as one event: RefereeAgent has no predict_stream."""
    response = agent.predict(request)
    for item in response.output:
        yield ResponsesAgentStreamEvent(
            type="response.output_item.done",
            item=item.model_dump(exclude_none=True),
            custom_outputs=response.custom_outputs,
        )
