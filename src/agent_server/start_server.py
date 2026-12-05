"""Start the MLflow AgentServer that the Databricks App runs with `uv run start-server`.

Serves POST /responses (OpenAI Responses API), POST /invocations, GET /health and GET /agent/info.
"""

# agent_server.agent switches credentials before MLflow is imported, so it must come first.
# isort: off
import agent_server.agent  # noqa: F401 - sets credentials and registers the handlers
from mlflow.genai.agent_server import AgentServer

# isort: on

server = AgentServer("ResponsesAgent")
app = server.app


def main() -> None:
    """Run uvicorn on port 8000, the port Databricks Apps sends requests to by default."""
    server.run(app_import_string="agent_server.start_server:app")
