"""Discovery through the Exa MCP service."""

import asyncio
import os
import re
from urllib.parse import urlsplit

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from vendor_intelligence.tools.fetch import Page, fetch_page
from vendor_intelligence.tools.hosts import host_belongs, url_is_official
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
        self._domains: dict[str, tuple[str, ...]] = {}
        self._aliases: dict[str, list[str]] = {}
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
                    text = "\n".join(block.text for block in result.content if block.type == "text")
                    if len(text) > 1_000_000:
                        raise SearchUnavailable("The search response was too large.")
                    urls = re.findall(r"(?m)^URL: (https://[^\s]+)", text)
                    return list(dict.fromkeys(urls))
        except Exception as error:
            raise search_failure(error) from None

    def known_as(self, vendor: str, *names: str) -> None:
        """Other names a candidate goes by (its product name beside its company), so the official
        domain of each is verified: Auth0's own site is not its parent company's."""
        found = self._aliases.setdefault(vendor.casefold(), [])
        seen = {vendor.casefold(), *(item.casefold() for item in found)}
        for name in names:
            if name.strip() and name.casefold() not in seen:
                found.append(name.strip())
                seen.add(name.casefold())

    @property
    def verified_domains(self) -> dict[str, str]:
        """Candidate (case-folded) -> the publisher domains that passed verification."""
        return {name: ", ".join(found) for name, found in self._domains.items() if found}

    async def official_domains(self, vendor: str) -> tuple[str, ...]:
        """Verified domains for a candidate, discovered once. Each name it goes by is checked on its
        own, in turn (the search service is rate limited); empty means none was verified."""
        key = vendor.casefold()
        if key not in self._domains:
            found: list[str] = []
            for name in [vendor, *self._aliases.get(key, [])]:
                try:
                    async with asyncio.timeout(60):
                        urls = await self._exa(f"{name[:80]} official website")
                        domain = await asyncio.to_thread(verify_official_domain, name, urls)
                except Exception as error:
                    if isinstance(error, SearchUnavailable):
                        self.identity_errors[key] = str(error)
                    continue
                if domain and domain not in found:
                    found.append(domain)
            if found:
                self.identity_errors.pop(key, None)
            self._domains[key] = tuple(found)
        return self._domains[key]

    async def search(self, query: str, candidate: str | None = None) -> list[str]:
        if not query.strip() or len(query) > 300:
            raise ValueError("Invalid public search query")
        if candidate is None:
            return await self._exa(query)
        domains = await self.official_domains(candidate)
        if not domains:
            if candidate.casefold() in self.identity_errors:
                raise SearchUnavailable(self.identity_errors[candidate.casefold()])
            return []
        urls: list[str] = []
        for domain in domains:
            restriction = f"site:{domain}"
            urls.extend(await self._exa(f"{query[: 299 - len(restriction)]} {restriction}"))
        return [
            url
            for url in dict.fromkeys(urls)
            if any(url_is_official(url, domain) for domain in domains)
        ]

    async def fetch(self, url: str, candidate: str) -> Page:
        domains = self._domains.get(candidate.casefold(), ())
        host = urlsplit(url).hostname or ""
        domain = next((item for item in domains if host_belongs(item, host)), None)
        return await asyncio.to_thread(fetch_page, url, domain or (domains[0] if domains else None))
