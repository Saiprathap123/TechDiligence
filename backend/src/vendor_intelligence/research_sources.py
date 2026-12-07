"""Read-only MCP discovery and HTTPS retrieval with pinned public addresses."""

import asyncio
import hashlib
import http.client
import ipaddress
import re
import socket
import ssl
import time
import tomllib
from dataclasses import dataclass
from html.parser import HTMLParser
from pathlib import Path
from urllib.parse import urlsplit
from urllib.robotparser import RobotFileParser

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from vendor_intelligence.research_contracts import SourceType

POLICY = tomllib.loads(Path(__file__).with_name("research-policy.toml").read_text("utf-8"))
USER_AGENT = "TechDiligenceResearch/0.1"
EXA_ENDPOINT = "https://mcp.exa.ai/mcp?tools=web_search_exa"
MAX_BYTES = 512_000


def source_matches_candidate(url: str, candidate: str) -> bool:
    """Attribution is explicit; a search hit or similar hostname proves nothing."""
    try:
        parsed = urlsplit(url)
        return bool(
            parsed.scheme == "https"
            and parsed.hostname in POLICY["official_domains"].get(candidate.casefold(), [])
            and not parsed.username
            and not parsed.password
            and not parsed.query
            and not parsed.fragment
            and parsed.port in (None, 443)
            and len(url) <= 2048
            and not any(ord(char) < 33 for char in url)
        )
    except ValueError:
        return False


def public_target(url: str) -> tuple[str, str, str]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or parsed.query
        or parsed.fragment
        or len(url) > 2048
        or any(ord(char) < 33 for char in url)
    ):
        raise ValueError("Only public HTTPS pages without credentials or query strings are allowed")
    host = parsed.hostname.encode("idna").decode("ascii")
    answers = socket.getaddrinfo(host, 443, type=socket.SOCK_STREAM)
    addresses = [str(answer[4][0]) for answer in answers]
    if not addresses or any(not ipaddress.ip_address(address).is_global for address in addresses):
        raise ValueError("Non-public network destination")
    return host, addresses[0], parsed.path or "/"


class TextExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.parts: list[str] = []
        self.hidden: list[bool] = []
        self.primary_parts: list[str] = []
        self.primary_depth = 0

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag in ("main", "article"):
            self.primary_depth += 1
        hidden = tag in ("script", "style", "noscript", "svg") or any(
            key == "hidden" or (key == "aria-hidden" and value == "true") for key, value in attrs
        )
        if tag not in ("br", "hr", "img", "input", "link", "meta", "source", "wbr"):
            self.hidden.append(hidden or any(self.hidden))

    def handle_endtag(self, tag: str) -> None:
        if tag in ("main", "article"):
            self.primary_depth = max(0, self.primary_depth - 1)
        if self.hidden and tag not in ("br", "hr", "img", "input", "link", "meta"):
            self.hidden.pop()

    def handle_data(self, data: str) -> None:
        if not any(self.hidden):
            self.parts.append(data)
            if self.primary_depth:
                self.primary_parts.append(data)


def visible_text(html: str) -> str:
    parser = TextExtractor()
    parser.feed(html)
    return " ".join(" ".join(parser.primary_parts or parser.parts).split())


def _request(url: str, limit: int = MAX_BYTES) -> tuple[int, str, bytes]:
    deadline = time.monotonic() + float(POLICY["execution"]["page_timeout_seconds"])
    host, address, path = public_target(url)

    # Connect to the validated IP, retaining hostname verification/SNI and Host.
    # There is no second DNS lookup, proxy, redirect, cookie, or authorization header.
    def remaining() -> float:
        seconds = deadline - time.monotonic()
        if seconds <= 0:
            raise TimeoutError("Source retrieval deadline reached")
        return seconds

    connection = http.client.HTTPSConnection(host, timeout=remaining())
    raw = socket.create_connection((address, 443), timeout=remaining())
    try:
        raw.settimeout(remaining())
        connection.sock = ssl.create_default_context().wrap_socket(raw, server_hostname=host)
        connection.sock.settimeout(remaining())
        connection.request(
            "GET",
            path,
            headers={
                "Host": host,
                "User-Agent": USER_AGENT,
                "Accept-Encoding": "identity",
                "Accept": "text/html,text/plain,text/markdown",
            },
        )
        connection.sock.settimeout(remaining())
        response = connection.getresponse()
        if response.getheader("Content-Encoding", "identity") != "identity":
            raise ValueError("Compressed responses are not supported")
        body = bytearray()
        while True:
            if connection.sock is not None:
                connection.sock.settimeout(remaining())
            else:
                remaining()
            chunk = response.read1(min(16384, limit + 1 - len(body)))
            body.extend(chunk)
            if len(body) > limit:
                raise ValueError("Page exceeds retrieval limit")
            if not chunk:
                break
        return response.status, response.getheader("Content-Type", ""), bytes(body)
    finally:
        connection.close()
        raw.close()


@dataclass
class Page:
    url: str
    text: str
    content_hash: str
    source_type: SourceType


def fetch_page(url: str, candidate: str) -> Page:
    parsed = urlsplit(url)
    # Validate before constructing even the robots request.
    public_target(url)
    status, _, robots = _request(f"https://{parsed.netloc}/robots.txt", 64_000)
    if status == 200:
        rules = RobotFileParser()
        rules.parse(robots.decode("utf-8", "replace").splitlines())
        if (
            not rules.can_fetch(USER_AGENT, url)
            or rules.crawl_delay(USER_AGENT)
            or rules.request_rate(USER_AGENT)
        ):
            raise ValueError("Robots policy blocks this fetch")
    elif status != 404:
        raise ValueError("Robots policy could not be checked")
    status, content_type, raw = _request(url)
    if status != 200 or not content_type.startswith(("text/html", "text/plain", "text/markdown")):
        raise ValueError("Unsupported or unavailable page; redirects are not followed")
    text = raw.decode("utf-8", "replace")
    if content_type.startswith("text/html"):
        text = visible_text(text)
    text = text[: POLICY["execution"]["page_text_characters"]]
    if not text.strip():
        raise ValueError("No readable source text")
    official = POLICY["official_domains"].get(candidate.casefold(), [])
    source_type: SourceType = "independent"
    if parsed.hostname in official:
        source_type = "official_documentation"
    elif parsed.hostname in ("reddit.com", "www.reddit.com", "news.ycombinator.com"):
        source_type = "community"
    return Page(url, text, hashlib.sha256(raw).hexdigest(), source_type)


class ResearchSources:
    async def search(self, query: str, candidate: str | None = None) -> list[str]:
        if not query.strip() or len(query) > 300:
            raise ValueError("Invalid public search query")
        if candidate is not None:
            domains = POLICY["official_domains"].get(candidate.casefold(), [])
            if not domains:
                return []
            restriction = "(" + " OR ".join(f"site:{host}" for host in domains) + ")"
            query = f"{query[: 299 - len(restriction)]} {restriction}"
        # Fixed endpoint; no client/user credentials are ever forwarded. No sampling,
        # elicitation, roots, arbitrary tools, or model-followed tool descriptions.
        async with (
            asyncio.timeout(25),
            httpx2.AsyncClient(
                timeout=httpx2.Timeout(15),
                follow_redirects=False,
                trust_env=False,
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
                        "objective": "Find official product documentation, pricing, deployment and "
                        "security pages. Return their source URLs. Exclude community opinions.",
                    },
                )
                if result.is_error:
                    raise ValueError("Search tool unavailable or free quota exhausted")
                text = "\n".join(block.text for block in result.content if block.type == "text")
                if len(text) > 60000:
                    raise ValueError("Search response exceeds limit")
                urls = re.findall(r"(?m)^URL: (https://[^\s]+)", text)
                return [
                    url
                    for url in dict.fromkeys(urls)
                    if candidate is None or source_matches_candidate(url, candidate)
                ][:5]

    async def fetch(self, url: str, candidate: str) -> Page:
        return await asyncio.to_thread(fetch_page, url, candidate)
