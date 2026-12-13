"""Tools from Databricks managed MCP servers, in the OpenAI tool format the agent sends to the model.

Adapted from the course's mcp.py. Only the Genie space is reached over MCP; Laws search is a custom function over
pgvector, which the managed Vector Search MCP server can't query.
"""

from collections.abc import Callable

import nest_asyncio
from databricks.sdk import WorkspaceClient
from databricks_mcp import DatabricksMCPClient
from pydantic import BaseModel

# DatabricksMCPClient calls asyncio.run(), which fails inside a notebook's or server's running event loop
nest_asyncio.apply()


class ToolInfo(BaseModel):
    """A tool for the agent: its name, its spec for the model, and the function that runs it."""

    name: str
    spec: dict
    exec_fn: Callable


def genie_mcp_url(workspace: WorkspaceClient, space_id: str) -> str:
    """URL of the managed MCP server for a Genie space."""
    return f"{workspace.config.host}/api/2.0/mcp/genie/{space_id}"


def _exec_fn(server_url: str, tool_name: str, workspace: WorkspaceClient) -> Callable[..., str]:
    def exec_fn(**kwargs: object) -> str:
        response = DatabricksMCPClient(server_url=server_url, workspace_client=workspace).call_tool(tool_name, kwargs)
        return "".join(content.text for content in response.content)

    return exec_fn


def create_mcp_tools(workspace: WorkspaceClient, server_urls: list[str]) -> list[ToolInfo]:
    """List the tools of each MCP server. Names, descriptions and input schemas come from the server."""
    tools = []
    for server_url in server_urls:
        for tool in DatabricksMCPClient(server_url=server_url, workspace_client=workspace).list_tools():
            spec = {
                "type": "function",
                "function": {
                    "name": tool.name,
                    "description": tool.description or f"Tool: {tool.name}",
                    "parameters": tool.inputSchema or {},
                },
            }
            tools.append(ToolInfo(name=tool.name, spec=spec, exec_fn=_exec_fn(server_url, tool.name, workspace)))
    return tools
