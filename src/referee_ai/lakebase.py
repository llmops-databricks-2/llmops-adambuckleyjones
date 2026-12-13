"""Connections to the project's Lakebase Postgres, shared by the vector store and session memory."""

import urllib.parse

import psycopg
from databricks.sdk import WorkspaceClient
from databricks.sdk.service.postgres import Database, DatabaseDatabaseSpec
from loguru import logger


def branch_name(project_id: str) -> str:
    """Return the project's production branch, where the synced tables and memory live."""
    return f"projects/{project_id}/branches/production"


def ensure_database(workspace: WorkspaceClient, project_id: str, database: str) -> None:
    """Create the Postgres database if the branch doesn't have it yet. Idempotent."""
    existing = {db.status.postgres_database for db in workspace.postgres.list_databases(parent=branch_name(project_id))}
    if database in existing:
        return
    workspace.postgres.create_database(
        parent=branch_name(project_id),
        database=Database(spec=DatabaseDatabaseSpec(postgres_database=database)),
        database_id=database.replace("_", "-"),
    ).wait()
    logger.info(f"Created Postgres database {database}")


def connect(workspace: WorkspaceClient, project_id: str, database: str) -> psycopg.Connection:
    """Open a connection to the project's first endpoint as the workspace client's identity, user or service principal.

    The password is a database credential fetched through the SDK, valid for an hour, so each connection gets a new
    one. A service principal's Postgres role is named after its application ID, which is its user_name.
    """
    postgres = workspace.postgres
    branch = next(iter(postgres.list_branches(parent=f"projects/{project_id}")))
    endpoint = next(iter(postgres.list_endpoints(parent=branch.name)))
    credential = postgres.generate_database_credential(endpoint=endpoint.name)
    user = workspace.current_user.me().user_name
    return psycopg.connect(
        f"postgresql://{urllib.parse.quote_plus(user)}:{credential.token}@{endpoint.status.hosts.host}:5432/"
        f"{database}?sslmode=require"
    )
