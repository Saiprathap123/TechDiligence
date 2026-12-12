"""Live check of the GitHub MCP connection, read-only. Needs GITHUB_MCP_TOKEN in the environment.

    uv run --env-file ../.env python spikes/github_mcp_live.py [owner/repo]

Shows which tools the server offers against our allowlist (the tool names we ask for come from
documentation; this is where they are confirmed), then reads the releases of one public repository
and prints how the result would be stored. Writes nothing.
"""

import asyncio
import sys

from vendor_intelligence.tools.github import page_from_result
from vendor_intelligence.tools.mcp_registry import GITHUB_TOOLS, McpTools, load_servers


async def main(target: str) -> None:
    servers = load_servers()
    if not servers:
        sys.exit("Set GITHUB_MCP_TOKEN first (a GitHub token; read access is enough).")
    tools = McpTools(servers)
    offered = await tools.tools()
    names = sorted(item["function"]["name"].removeprefix("github_") for item in offered)
    print("offered to agents:", names or "NOTHING (server unreachable or token refused)")
    print("allowlisted but not offered by the server:", sorted(GITHUB_TOOLS - set(names)))
    if "list_releases" not in names:
        return
    owner, repo = target.split("/")
    arguments = {"owner": owner, "repo": repo}
    text = await tools.call("github_list_releases", arguments)
    page = page_from_result("list_releases", arguments, text, set())
    print(f"\n{page.url}\n{page.source_type}, {len(text)} characters\n{text[:500]}")


asyncio.run(main(sys.argv[1] if len(sys.argv) > 1 else "supabase/supabase"))
