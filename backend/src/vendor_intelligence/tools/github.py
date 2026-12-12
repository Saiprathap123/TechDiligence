"""What a GitHub tool result is a page of, and whether it speaks for the vendor.

The text a GitHub MCP tool returns becomes a page in a researcher's workspace, so findings cite
exact passages of it like any other source. It counts as official only when it comes from a
repository owned by the GitHub organization that was verified for that vendor (the one whose
listed website matched the vendor's official domain). Anything else is community material, which
never establishes security, pricing or contractual facts.
"""

import hashlib
from typing import Any
from urllib.parse import quote

from vendor_intelligence.tools.fetch import Page

CONTENT_TOOLS = {
    "get_file_contents",
    "get_latest_release",
    "list_releases",
    "get_release_by_tag",
    "list_tags",
    "list_commits",
    "get_commit",
    "list_issues",
    "search_issues",
}


def _clean(value: Any) -> str:
    return quote(str(value or "").strip("/"), safe="/")


def page_url(tool: str, args: dict[str, Any]) -> str:
    """The github.com address the result describes. A short label after # keeps two different
    calls on one page (two commit lists) from being taken for the same page."""
    owner, repo = _clean(args.get("owner")), _clean(args.get("repo"))
    base = f"https://github.com/{owner}/{repo}" if owner and repo else "https://github.com"
    if tool == "get_file_contents":
        path = _clean(args.get("path"))
        where = f"{base}/blob/{_clean(args.get('ref')) or 'HEAD'}/{path}" if path else base
    elif tool in ("get_latest_release", "list_releases"):
        where = f"{base}/releases"
    elif tool == "get_release_by_tag":
        where = f"{base}/releases/tag/{_clean(args.get('tag'))}"
    elif tool in ("list_tags",):
        where = f"{base}/tags"
    elif tool == "get_commit":
        where = f"{base}/commit/{_clean(args.get('sha'))}"
    elif tool == "list_commits":
        where = f"{base}/commits"
    elif tool in ("list_issues", "search_issues"):
        where = f"{base}/issues"
    else:
        where = f"https://github.com/search?q={quote(str(args.get('query', '')))}"
    label = hashlib.sha256(f"{tool}{sorted(args.items())}".encode()).hexdigest()[:8]
    return f"{where}#{tool}-{label}"


def page_from_result(tool: str, args: dict[str, Any], text: str, verified_logins: set[str]) -> Page:
    owner = str(args.get("owner", "")).casefold()
    official = (
        tool in CONTENT_TOOLS and owner and owner in {item.casefold() for item in verified_logins}
    )
    return Page(
        page_url(tool, args),
        text,
        hashlib.sha256(text.encode()).hexdigest(),
        "official_documentation" if official else "community",
    )
