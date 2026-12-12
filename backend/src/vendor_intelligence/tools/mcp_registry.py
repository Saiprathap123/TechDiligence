"""Read-only access to other apps through their MCP servers.

Each server is listed in configuration with an allowlist of tools. Nothing else is reachable: a
tool the server offers but the allowlist does not name is neither shown to an agent nor callable,
whatever the server says about itself. Servers get only their own token, never a user's login, and
what they return is untrusted data like any fetched page. Write tools are not supported here.
"""

import asyncio
import json
import os
import re
from collections.abc import AsyncIterator, Callable
from contextlib import AbstractAsyncContextManager, asynccontextmanager
from dataclasses import dataclass, field
from typing import Any

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client
from mcp.types import EmbeddedResource, TextContent, TextResourceContents

GITHUB_URL = "https://api.githubcopilot.com/mcp/"
# What a researcher may read from GitHub. Names are checked against the server's own list at run
# time; one the server does not have is simply not offered.
GITHUB_TOOLS = frozenset(
    {
        "get_file_contents",
        "get_latest_release",
        "list_releases",
        "get_release_by_tag",
        "list_tags",
        "list_commits",
        "get_commit",
        "list_issues",
        "search_issues",
        "search_repositories",
    }
)
MAX_RESULT_BYTES = 2_000_000  # a security guard on what one tool call may return
CALL_TIMEOUT_SECONDS = 40
NAME = re.compile(r"[a-z][a-z0-9_]{0,23}")


@dataclass(frozen=True)
class McpServer:
    name: str
    url: str
    token_env: str
    allowed_tools: frozenset[str]
    headers: dict[str, str] = field(default_factory=dict)

    @property
    def token(self) -> str | None:
        return os.environ.get(self.token_env) or None


def load_servers(environ: dict[str, str] | None = None) -> list[McpServer]:
    """Servers from MCP_SERVERS_JSON, plus GitHub when GITHUB_MCP_TOKEN is set. A server without
    its token is left out, so a missing secret means no access, never anonymous access."""
    env = os.environ if environ is None else environ
    servers: list[McpServer] = []
    if env.get("GITHUB_MCP_TOKEN"):
        servers.append(
            McpServer(
                "github",
                env.get("GITHUB_MCP_URL", GITHUB_URL),
                "GITHUB_MCP_TOKEN",
                GITHUB_TOOLS,
                # Asks the server itself for read tools only; the allowlist is enforced here too.
                {"X-MCP-Readonly": "true", "X-MCP-Toolsets": "repos,issues"},
            )
        )
    for item in json.loads(env.get("MCP_SERVERS_JSON", "[]") or "[]"):
        name = str(item["name"])
        if not NAME.fullmatch(name) or any(known.name == name for known in servers):
            raise ValueError(f"MCP server name {name!r} is invalid or repeated")
        if not str(item["url"]).startswith("https://"):
            raise ValueError(f"MCP server {name} must use https")
        servers.append(
            McpServer(
                name,
                str(item["url"]),
                str(item["token_env"]),
                frozenset(map(str, item["allowed_tools"])),
                {str(k): str(v) for k, v in item.get("headers", {}).items()},
            )
        )
    return [server for server in servers if env.get(server.token_env)]


Connector = Callable[[McpServer], AbstractAsyncContextManager[Client]]


@asynccontextmanager
async def connect_http(server: McpServer) -> AsyncIterator[Client]:
    """One short-lived client: no redirects, no proxy settings, only this server's own token."""
    async with httpx2.AsyncClient(
        timeout=httpx2.Timeout(20),
        follow_redirects=False,
        trust_env=False,
        headers={**server.headers, "Authorization": f"Bearer {server.token}"},
    ) as http:
        transport = streamable_http_client(server.url, http_client=http, max_sse_event_size=64000)
        async with Client(transport, read_timeout_seconds=30) as client:
            yield client


class McpTools:
    """The allowlisted tools of the configured servers, as agent tools, and calls to them.

    An agent tool is named `<server>_<tool>`, which is also how a call is routed back."""

    def __init__(self, servers: list[McpServer], connector: Connector = connect_http) -> None:
        self.servers = {server.name: server for server in servers}
        self._connector = connector
        self._offered: list[dict[str, Any]] | None = None
        self._routes: dict[str, tuple[McpServer, str]] = {}

    async def tools(self) -> list[dict[str, Any]]:
        """Agent tool definitions, discovered once. A server that cannot be reached offers none."""
        if self._offered is None:
            offered: list[dict[str, Any]] = []
            for server in self.servers.values():
                try:
                    async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
                        async with self._connector(server) as client:
                            listed = (await client.list_tools()).tools
                except Exception:
                    continue
                for tool in listed:
                    if tool.name not in server.allowed_tools:
                        continue
                    key = f"{server.name}_{tool.name}"
                    self._routes[key] = (server, tool.name)
                    schema = dict(tool.input_schema or {"type": "object", "properties": {}})
                    offered.append(
                        {
                            "type": "function",
                            "function": {
                                "name": key,
                                "description": f"[{server.name}, read-only] "
                                f"{(tool.description or '').strip()[:600]}",
                                "parameters": schema,
                            },
                        }
                    )
            self._offered = offered
        return self._offered

    def handles(self, name: str) -> bool:
        return name in self._routes

    def parts(self, name: str) -> tuple[str, str]:
        server, tool = self._routes[name]
        return server.name, tool

    async def call(self, name: str, arguments: dict[str, Any]) -> str:
        """The text a read tool returns. Raises ValueError with a short reason on any failure."""
        route = self._routes.get(name)
        if route is None:
            raise ValueError("This tool is not available")
        server, tool = route
        if tool not in server.allowed_tools:  # defence in depth: the route table is built the same
            raise ValueError("This tool is not allowed")
        try:
            async with asyncio.timeout(CALL_TIMEOUT_SECONDS):
                async with self._connector(server) as client:
                    result = await client.call_tool(tool, arguments)
        except TimeoutError:
            raise ValueError("The tool timed out") from None
        except Exception:
            raise ValueError("The tool could not be reached") from None
        # File contents arrive as embedded resources, other results as text; media are ignored.
        pieces: list[str] = []
        for block in result.content:
            if isinstance(block, TextContent):
                pieces.append(block.text)
            elif isinstance(block, EmbeddedResource) and isinstance(
                block.resource, TextResourceContents
            ):
                pieces.append(block.resource.text)
        text = "\n".join(pieces)
        if result.is_error:
            raise ValueError(f"The tool reported an error: {text[:160]}")
        if len(text.encode()) > MAX_RESULT_BYTES:
            raise ValueError("The tool returned too much")
        return text
