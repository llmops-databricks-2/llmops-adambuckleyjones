"""Start the MLflow AgentServer that the Databricks App runs with `uv run start-server`.

Serves the chat page at GET /, POST /responses (OpenAI Responses API), POST /invocations, GET /health and
GET /agent/info.
"""

# agent_server.agent switches credentials before MLflow is imported, so it must come first.
# isort: off
import agent_server.agent  # noqa: F401 - sets credentials and registers the handlers
from mlflow.genai.agent_server import AgentServer

# isort: on
from pathlib import Path

from fastapi.responses import HTMLResponse

server = AgentServer("ResponsesAgent")
app = server.app
CHAT_PAGE = (Path(__file__).parent / "chat.html").read_text()


# HEAD too: the Apps platform probes HEAD / and got 405 once this route took GET /.
@app.api_route("/", methods=["GET", "HEAD"], response_class=HTMLResponse, include_in_schema=False)
def chat_page() -> str:
    """Serve the chat page; it calls /responses on the same origin, signed in through the Apps proxy."""
    return CHAT_PAGE


def main() -> None:
    """Run uvicorn on port 8000, the port Databricks Apps sends requests to by default."""
    server.run(app_import_string="agent_server.start_server:app")
