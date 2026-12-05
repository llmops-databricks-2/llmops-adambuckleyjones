"""Switch the server process to the agent's service principal before MLflow or any agent client starts.

The App's own service principal only reads the two UC secrets. Every client created afterwards (Gateway, Lakebase,
Genie, MLflow) authenticates as the agent's service principal through the environment.
"""

import os

from databricks.sdk import WorkspaceClient

from referee_ai.config import ProjectConfig

SECRETS = {"DATABRICKS_CLIENT_ID": "databricks_client_id", "DATABRICKS_CLIENT_SECRET": "databricks_client_secret"}


def read_uc_secret(workspace: WorkspaceClient, full_name: str) -> str:
    """Return the value of a Unity Catalog secret. Fails if the caller can't read it."""
    # databricks-sdk 0.118 has no include_value on secrets_uc.get_secret, so call the API directly
    response = workspace.api_client.do(
        "GET", f"/api/2.1/unity-catalog/secrets/{full_name}", query={"include_value": "true"}
    )
    return response["effective_value"]


def setup_auth(cfg: ProjectConfig) -> None:
    """Read the agent's client id and secret from UC secrets and make them the process credentials."""
    workspace = WorkspaceClient()
    credentials = {env: read_uc_secret(workspace, f"{cfg.full_schema_name}.{key}") for env, key in SECRETS.items()}
    os.environ.update({**credentials, "DATABRICKS_HOST": workspace.config.host})
    # A local run reads the secrets with your profile; dropping it leaves only the agent's credentials, as in the App
    os.environ.pop("DATABRICKS_CONFIG_PROFILE", None)
