"""Read-only GitHub access through MCP, against an in-process stand-in for the server."""

import asyncio
import json

import pytest
from mcp import Client
from mcp.server.mcpserver import MCPServer

from vendor_intelligence.agents.researcher import Workspace, run_tool
from vendor_intelligence.domain.contracts import Candidate
from vendor_intelligence.tools import search as search_module
from vendor_intelligence.tools.github import page_from_result, page_url
from vendor_intelligence.tools.mcp_registry import (
    GITHUB_TOOLS,
    McpServer,
    McpTools,
    load_servers,
)
from vendor_intelligence.tools.search import ResearchSources

calls: list[tuple[str, dict]] = []


def fake_github() -> MCPServer:
    server = MCPServer("github")

    @server.tool()
    def list_releases(owner: str, repo: str) -> str:
        calls.append(("list_releases", {"owner": owner, "repo": repo}))
        return json.dumps([{"tag": "v2.1.0", "published": "2026-11-02"}])

    @server.tool()
    def get_file_contents(owner: str, repo: str, path: str = "", ref: str = "") -> str:
        calls.append(("get_file_contents", {"owner": owner, "repo": repo, "path": path}))
        return "MIT License. Permission is hereby granted, free of charge."

    @server.tool()
    def search_repositories(query: str) -> str:
        return json.dumps([{"full_name": "acme/acme-sdk"}])

    @server.tool()
    def create_issue(owner: str, repo: str, title: str) -> str:  # a write tool: never reachable
        calls.append(("create_issue", {"title": title}))
        return "created"

    @server.tool()
    def broken(owner: str) -> str:
        raise RuntimeError("secret server detail")

    return server


def tools_for(server: MCPServer | None = None, allowed=GITHUB_TOOLS) -> McpTools:
    stand_in = server or fake_github()
    entry = McpServer("github", "https://example.invalid/mcp/", "UNUSED", frozenset(allowed))
    return McpTools([entry], lambda _entry: Client(stand_in))


@pytest.fixture(autouse=True)
def clear_calls():
    calls.clear()


def test_only_allowlisted_tools_are_offered_and_named_by_their_server():
    offered = asyncio.run(tools_for().tools())
    names = {item["function"]["name"] for item in offered}
    assert names == {
        "github_list_releases",
        "github_get_file_contents",
        "github_search_repositories",
    }
    assert "github_create_issue" not in names and "github_broken" not in names
    assert all("read-only" in item["function"]["description"] for item in offered)
    assert all(item["function"]["parameters"]["type"] == "object" for item in offered)


def test_a_write_tool_cannot_be_called_even_by_its_full_name():
    tools = tools_for()
    asyncio.run(tools.tools())
    assert not tools.handles("github_create_issue")
    with pytest.raises(ValueError, match="not available"):
        asyncio.run(tools.call("github_create_issue", {"owner": "a", "repo": "b", "title": "x"}))
    assert calls == []  # nothing reached the server


def test_a_read_tool_returns_its_text_and_failures_say_little():
    tools = tools_for(allowed=GITHUB_TOOLS | {"broken"})
    asyncio.run(tools.tools())
    text = asyncio.run(tools.call("github_list_releases", {"owner": "acme", "repo": "sdk"}))
    assert "v2.1.0" in text and calls == [("list_releases", {"owner": "acme", "repo": "sdk"})]
    with pytest.raises(ValueError) as failure:
        asyncio.run(tools.call("github_broken", {"owner": "acme"}))
    assert "secret server detail" not in str(failure.value) or "error" in str(failure.value)


def test_a_server_that_cannot_be_reached_offers_nothing_instead_of_failing_the_run():
    class Down:
        async def __aenter__(self):
            raise ConnectionError("no route")

        async def __aexit__(self, *exc):
            return False

    entry = McpServer("github", "https://example.invalid/", "UNUSED", GITHUB_TOOLS)
    assert asyncio.run(McpTools([entry], lambda _e: Down()).tools()) == []


def test_servers_exist_only_with_their_own_token_and_over_https():
    assert load_servers({}) == []
    (github,) = load_servers({"GITHUB_MCP_TOKEN": "t"})
    assert github.name == "github" and github.allowed_tools == GITHUB_TOOLS
    assert github.headers["X-MCP-Readonly"] == "true"  # asks the server for read tools only
    assert github.url.startswith("https://")
    # A configured server whose token is missing is left out: no token, no access.
    extra = json.dumps(
        [
            {
                "name": "docs",
                "url": "https://docs.example/mcp",
                "token_env": "DOCS_TOKEN_XYZ",
                "allowed_tools": ["read_page"],
            }
        ]
    )
    assert [item.name for item in load_servers({"MCP_SERVERS_JSON": extra})] == []
    for bad in (
        [{"name": "x", "url": "http://plain.example", "token_env": "T", "allowed_tools": []}],
        [{"name": "Bad Name", "url": "https://a.example", "token_env": "T", "allowed_tools": []}],
    ):
        with pytest.raises(ValueError):
            load_servers({"MCP_SERVERS_JSON": json.dumps(bad)})
    with pytest.raises(ValueError, match="repeated"):
        load_servers(
            {
                "GITHUB_MCP_TOKEN": "t",
                "MCP_SERVERS_JSON": json.dumps(
                    [
                        {
                            "name": "github",
                            "url": "https://a.example",
                            "token_env": "T",
                            "allowed_tools": [],
                        }
                    ]
                ),
            }
        )


def test_a_result_is_official_only_for_the_verified_organization():
    args = {"owner": "Acme", "repo": "sdk"}
    own = page_from_result("list_releases", args, "v1", {"acme"})
    assert own.source_type == "official_documentation"  # the login matches in any case
    assert own.url.startswith("https://github.com/Acme/sdk/releases#list_releases-")
    other = page_from_result(
        "list_releases", {"owner": "someone-else", "repo": "sdk"}, "v1", {"acme"}
    )
    assert other.source_type == "community"
    assert page_from_result("list_releases", args, "v1", set()).source_type == "community"
    # A search names repositories; it never speaks for a vendor.
    assert (
        page_from_result("search_repositories", {"query": "acme"}, "x", {"acme"}).source_type
        == "community"
    )
    # Two different calls on one page are two different pages.
    assert page_url("list_commits", args) != page_url("list_commits", {**args, "author": "bob"})
    assert page_url("get_file_contents", {**args, "path": "LICENSE", "ref": "main"}).startswith(
        "https://github.com/Acme/sdk/blob/main/LICENSE#"
    )


def agent_context(sources):
    class Context:
        pass

    class Runtime:
        context = Context()

    Runtime.context.sources = sources
    Runtime.context.owner = None
    return Runtime()


def test_a_researcher_reads_the_vendors_repository_and_gets_a_citeable_official_page(monkeypatch):
    sources = ResearchSources()
    sources.mcp = tools_for()
    sources._github["acme"] = ("acme",)
    asyncio.run(sources.mcp.tools())
    workspace = Workspace()
    state = {
        "candidate": Candidate(id="acme", name="Acme", vendor="Acme", query="acme docs"),
        "workspace": workspace,
    }
    runtime = agent_context(sources)
    result, note = asyncio.run(
        run_tool("github_list_releases", {"owner": "acme", "repo": "sdk"}, state, runtime)
    )
    page = workspace.store.pages[result["page_id"]]
    assert page.source_type == "official_documentation" and "v2.1.0" in page.text
    assert note.startswith("github_list_releases -> p1=https://github.com/acme/sdk/releases#")
    found, _ = workspace.store.passage(f"{result['page_id']}:0")[0], None
    assert found is page  # a finding can cite a passage of it
    again, _ = asyncio.run(
        run_tool("github_list_releases", {"owner": "acme", "repo": "sdk"}, state, runtime)
    )
    assert again["note"] == "already loaded" and len(calls) == 2  # asked twice, stored once
    stranger, _ = asyncio.run(
        run_tool("github_list_releases", {"owner": "someone-else", "repo": "sdk"}, state, runtime)
    )
    assert workspace.store.pages[stranger["page_id"]].source_type == "community"


def test_the_researcher_is_offered_github_tools_only_when_a_server_is_configured(monkeypatch):
    monkeypatch.delenv("GITHUB_MCP_TOKEN", raising=False)
    monkeypatch.delenv("MCP_SERVERS_JSON", raising=False)
    assert asyncio.run(ResearchSources().mcp_tools()) == []
    assert not ResearchSources().mcp_handles("github_list_releases")


def test_sources_keep_the_organization_that_proved_the_vendors_domain(monkeypatch):
    async def exa(self, query):
        return ["https://acme.com/"]

    monkeypatch.setattr(ResearchSources, "_exa", exa)
    monkeypatch.setattr(
        search_module, "verify_identity", lambda name, urls: ("acme.com", "acme-inc")
    )
    sources = ResearchSources()
    assert sources.official_github("Acme") == ()  # nothing is trusted before it is verified
    asyncio.run(sources.official_domains("Acme"))
    assert sources.official_github("acme") == ("acme-inc",)
