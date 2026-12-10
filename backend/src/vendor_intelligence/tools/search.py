"""Discovery through the Exa MCP service."""

import asyncio
import os
import re

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from vendor_intelligence.tools.fetch import Page, fetch_page
from vendor_intelligence.tools.hosts import url_is_official
from vendor_intelligence.tools.identity import verify_official_domain

EXA_ENDPOINT = "https://mcp.exa.ai/mcp?tools=web_search_exa"


class SearchUnavailable(ValueError):
    """The search service failed. Its message is written for the user and is safe to show."""


def exa_headers() -> dict[str, str]:
    """Optional Exa API key (a free account) for your own allowance; sent as a header,
    never in the URL, and only to the fixed Exa endpoint."""
    key = os.environ.get("EXA_API_KEY", "").strip()
    return {"Authorization": f"Bearer {key}"} if key else {}


def search_failure(error: BaseException) -> SearchUnavailable:
    """Turn whatever the MCP client raised, often nested in an exception group, into a
    plain statement of what went wrong, without raw provider text."""
    inner = error
    while isinstance(inner, BaseExceptionGroup) and inner.exceptions:
        inner = inner.exceptions[0]
    if isinstance(inner, SearchUnavailable):
        return inner
    if isinstance(inner, TimeoutError):
        return SearchUnavailable("The search service timed out.")
    if "rate limit" in str(inner).casefold():
        return SearchUnavailable(
            "The search service's free rate limit was reached; set EXA_API_KEY "
            "(a free Exa account) for your own allowance."
        )
    return SearchUnavailable("The search service is unavailable.")


class ResearchSources:
    """Discovery through the keyless Exa MCP service; one instance serves one request."""

    def __init__(self) -> None:
        self._domains: dict[str, str | None] = {}
        self.identity_errors: dict[str, str] = {}

    async def _exa(self, query: str) -> list[str]:
        # Fixed endpoint. Only our own optional Exa key is ever sent, as a header; no user
        # credentials are forwarded. No sampling, elicitation, roots, arbitrary tools, or
        # model-followed tool descriptions.
        try:
            async with (
                asyncio.timeout(25),
                httpx2.AsyncClient(
                    timeout=httpx2.Timeout(15),
                    follow_redirects=False,
                    trust_env=False,
                    headers=exa_headers(),
                ) as http,
            ):
                transport = streamable_http_client(
                    EXA_ENDPOINT,
                    http_client=http,
                    max_sse_event_size=64000,
                )
                async with Client(transport, read_timeout_seconds=20) as client:
                    result = await client.call_tool(
                        "web_search_exa",
                        {
                            "query": query,
                            "numResults": 5,
                            "objective": "Find official product documentation, pricing, "
                            "deployment and security pages. Return their source URLs. "
                            "Exclude community opinions.",
                        },
                    )
                    if result.is_error:
                        raise SearchUnavailable("The search service reported an error.")
                    text = "\n".join(
                        block.text for block in result.content if block.type == "text"
                    )
                    if len(text) > 1_000_000:
                        raise SearchUnavailable("The search response was too large.")
                    urls = re.findall(r"(?m)^URL: (https://[^\s]+)", text)
                    return list(dict.fromkeys(urls))
        except Exception as error:
            raise search_failure(error) from None

    @property
    def verified_domains(self) -> dict[str, str]:
        """Candidate (case-folded) -> the publisher domain that passed verification."""
        return {name: domain for name, domain in self._domains.items() if domain}

    async def official_domain(self, candidate: str) -> str | None:
        """Verified vendor domain, discovered once per candidate. None means unverified."""
        key = candidate.casefold()
        if key not in self._domains:
            try:
                async with asyncio.timeout(60):
                    urls = await self._exa(f"{candidate[:80]} official website")
                    self._domains[key] = await asyncio.to_thread(
                        verify_official_domain, candidate, urls
                    )
            except Exception as error:
                self._domains[key] = None
                if isinstance(error, SearchUnavailable):
                    self.identity_errors[key] = str(error)
        return self._domains[key]

    async def search(self, query: str, candidate: str | None = None) -> list[str]:
        if not query.strip() or len(query) > 300:
            raise ValueError("Invalid public search query")
        domain = None
        if candidate is not None:
            domain = await self.official_domain(candidate)
            if domain is None:
                if candidate.casefold() in self.identity_errors:
                    raise SearchUnavailable(self.identity_errors[candidate.casefold()])
                return []
            restriction = f"site:{domain}"
            query = f"{query[: 299 - len(restriction)]} {restriction}"
        urls = await self._exa(query)
        return [url for url in urls if domain is None or url_is_official(url, domain)]

    async def fetch(self, url: str, candidate: str) -> Page:
        return await asyncio.to_thread(fetch_page, url, self._domains.get(candidate.casefold()))
