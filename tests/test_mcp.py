"""MCP tools are built from the server's tool list, and each tool calls its own server."""

from types import SimpleNamespace

import pytest

from referee_ai import mcp


class FakeMCPClient:
    """Stands in for DatabricksMCPClient: two tools, and records every call."""

    calls: list = []

    def __init__(self, server_url: str, workspace_client: object) -> None:
        self.server_url = server_url

    def list_tools(self) -> list[SimpleNamespace]:
        """Return one tool with a description and schema, and one without."""
        return [
            SimpleNamespace(name="query_space", description="Ask the Laws space", inputSchema={"type": "object"}),
            SimpleNamespace(name="no_description", description=None, inputSchema=None),
        ]

    def call_tool(self, tool_name: str, arguments: dict) -> SimpleNamespace:
        """Record the call and return the answer in two text parts."""
        FakeMCPClient.calls.append((self.server_url, tool_name, arguments))
        return SimpleNamespace(content=[SimpleNamespace(text="Law 12 has "), SimpleNamespace(text="6 sections")])


@pytest.fixture(autouse=True)
def fake_client(monkeypatch: pytest.MonkeyPatch) -> None:
    """Replace the real MCP client in every test."""
    FakeMCPClient.calls = []
    monkeypatch.setattr(mcp, "DatabricksMCPClient", FakeMCPClient)


def test_specs_come_from_the_server() -> None:
    """Tool specs use the server's names, descriptions and schemas, with defaults when missing."""
    tools = mcp.create_mcp_tools(workspace=None, server_urls=["https://host/api/2.0/mcp/genie/abc"])

    assert [tool.name for tool in tools] == ["query_space", "no_description"]
    assert tools[0].spec == {
        "type": "function",
        "function": {"name": "query_space", "description": "Ask the Laws space", "parameters": {"type": "object"}},
    }
    assert tools[1].spec["function"]["description"] == "Tool: no_description"
    assert tools[1].spec["function"]["parameters"] == {}


def test_exec_fn_calls_its_own_server_and_tool_and_joins_the_text() -> None:
    """A tool from the second server calls that server, and its text parts are joined."""
    tools = mcp.create_mcp_tools(workspace=None, server_urls=["https://a", "https://b"])

    result = tools[2].exec_fn(query="List the sections of Law 12")

    assert result == "Law 12 has 6 sections"
    assert FakeMCPClient.calls == [("https://b", "query_space", {"query": "List the sections of Law 12"})]


def test_genie_mcp_url() -> None:
    """The Genie MCP URL is the workspace host plus the space id."""
    workspace = SimpleNamespace(config=SimpleNamespace(host="https://dbc.cloud.databricks.com"))

    assert mcp.genie_mcp_url(workspace, "01f1") == "https://dbc.cloud.databricks.com/api/2.0/mcp/genie/01f1"
