"""Read-only MCP discovery and HTTPS retrieval with pinned public addresses."""

import asyncio
import hashlib
import http.client
import ipaddress
import json
import os
import re
import socket
import ssl
import time
import zlib
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import quote, urljoin, urlsplit
from urllib.robotparser import RobotFileParser

import httpx2
from mcp import Client
from mcp.client.streamable_http import streamable_http_client

from vendor_intelligence.research_contracts import SourceType


@dataclass(frozen=True)
class Limits:
    """Termination and safety guards only; nothing here restricts what agents may research."""

    agent_max_steps: int = 80  # per researcher: the loop must be able to stop
    max_gap_rounds: int = 2  # follow-up rounds after the first verification: must be able to stop
    timeout_seconds: int = int(os.environ.get("RESEARCH_TIMEOUT_SECONDS", "3600"))  # hang guard
    page_timeout_seconds: int = 8  # per page request
    researcher_idle_timeout_seconds: int = 300  # no activity at all in a researcher


LIMITS = Limits()
USER_AGENT = "TechDiligenceResearch/0.1"
EXA_ENDPOINT = "https://mcp.exa.ai/mcp?tools=web_search_exa"
MAX_BYTES = 2_000_000
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 3


# Domains whose subdomains belong to unrelated parties. Trust never extends to siblings.
SHARED_HOSTING = (
    "github.io", "gitlab.io", "githubusercontent.com", "vercel.app", "netlify.app",
    "pages.dev", "workers.dev", "herokuapp.com", "onrender.com", "fly.dev", "readthedocs.io",
    "gitbook.io", "notion.site", "medium.com", "wordpress.com", "blogspot.com", "substack.com",
    "web.app", "firebaseapp.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com",
    "github.com", "ngrok.io",
)
GITHUB_RESERVED = {
    "sponsors", "orgs", "features", "about", "pricing", "login", "join", "topics", "marketplace",
    "enterprise", "settings", "explore", "collections", "events", "customer-stories", "readme",
}
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")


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


def host_belongs(domain: str, host: str) -> bool:
    """A host is the domain itself or a subdomain; shared-hosting domains match exactly."""
    domain, host = domain.casefold(), host.casefold()
    if host == domain:
        return True
    if any(domain == shared or domain.endswith("." + shared) for shared in SHARED_HOSTING):
        return False
    return host.endswith("." + domain)


def url_is_official(url: str, domain: str) -> bool:
    """URL hygiene plus membership in an independently verified vendor domain."""
    try:
        parsed = urlsplit(url)
        return bool(
            parsed.scheme == "https"
            and parsed.hostname
            and host_belongs(domain, parsed.hostname)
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


def bare(host: str) -> str:
    host = host.casefold().rstrip(".")
    return host[4:] if host.startswith("www.") else host


NAME_SUFFIXES = ("", "hq", "io", "ai", "app", "labs", "inc", "dev", "cloud", "data")
SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}


def vendor_forms(candidate: str) -> set[str]:
    """Squashed names a vendor's own domain label or GitHub login may take."""
    words = re.findall(r"[a-z0-9]+", candidate.casefold())
    # The vendor is named by the leading words ("new relic", "arize"), never a later word.
    bases = {"".join(words[:count]) for count in range(1, len(words) + 1)}
    return {base + suffix for base in bases if len(base) >= 4 for suffix in NAME_SUFFIXES}


def names_vendor(candidate: str, label: str) -> bool:
    """The label must be the vendor's name (plus at most a short suffix), not merely contain it."""
    return re.sub(r"[^a-z0-9]", "", label.casefold()) in vendor_forms(candidate)


def domain_names_vendor(candidate: str, domain: str) -> bool:
    """The domain's label, or its name plus TLD (fly.io -> flyio), must be the vendor name."""
    parts = domain.casefold().split(".")
    if len(parts) < 2:
        return False
    keep = 3 if len(parts) > 2 and parts[-2] in SECOND_LEVEL else 2
    registrable = "".join(parts[-keep:])
    return names_vendor(candidate, domain_label(domain)) or names_vendor(candidate, registrable)


def domain_label(domain: str) -> str:
    labels = domain.casefold().split(".")[:-1]
    if len(labels) > 1 and labels[-1] in SECOND_LEVEL:
        labels = labels[:-1]
    return labels[-1] if labels else ""


class LinkExtractor(HTMLParser):
    def __init__(self) -> None:
        super().__init__(convert_charrefs=True)
        self.links: list[str] = []

    def handle_starttag(self, tag: str, attrs: list[tuple[str, str | None]]) -> None:
        if tag == "a":
            self.links.extend(value for key, value in attrs if key == "href" and value)


def github_organizations(html: str) -> list[str]:
    parser = LinkExtractor()
    parser.feed(html)
    found: list[str] = []
    for link in parser.links:
        match = re.match(r"https://(?:www\.)?github\.com/([^/?#]+)", link)
        if match and match[1].casefold() not in GITHUB_RESERVED and LOGIN.fullmatch(match[1]):
            if match[1] not in found:
                found.append(match[1])
    return found[:3]


def github_logins(candidate: str) -> list[str]:
    """Organizations GitHub finds for the name; each is a lead until its website points back."""
    query = quote(f"{re.sub(r'[^A-Za-z0-9 ]', ' ', candidate)[:60]} type:org")
    status, _, body = _request(
        f"https://api.github.com/search/users?q={query}&per_page=5",
        64_000,
        accept="application/json",
        allow_query=True,
    )
    if status != 200:
        return []
    items = json.loads(body.decode("utf-8", "replace")).get("items", [])
    return [
        item["login"]
        for item in items
        if isinstance(item, dict)
        and isinstance(item.get("login"), str)
        and LOGIN.fullmatch(item["login"])
    ]


def github_website(login: str) -> str | None:
    """Public organization/user website field; unauthenticated, read-only, bounded."""
    for kind in ("orgs", "users"):
        status, _, body = _request(
            f"https://api.github.com/{kind}/{login}", 64_000, accept="application/json"
        )
        if status == 200:
            try:
                blog = json.loads(body.decode("utf-8", "replace")).get("blog")
            except ValueError:
                return None
            if isinstance(blog, str) and blog.strip():
                value = blog.strip()
                return urlsplit(value if "://" in value else "https://" + value).hostname
            return None
        if status != 404:
            return None
    return None


def verify_official_domain(candidate: str, search_urls: list[str]) -> str | None:
    """Accept a vendor domain only if its label is the vendor's name and a GitHub organization
    bearing the vendor's name lists that domain as its website. A search hit alone proves
    nothing; unverifiable identity returns None and findings stay unknown. This is a
    heuristic: it does not defend against a look-alike domain registered with a matching
    GitHub organization, so the verified domain is shown to the user."""
    hosts: dict[str, str] = {}
    for url in search_urls:
        try:
            host = urlsplit(url).hostname
        except ValueError:
            continue
        if host and domain_names_vendor(candidate, bare(host)):
            hosts.setdefault(bare(host), host)
    guesses = [
        value
        for value in sorted(vendor_forms(candidate), key=len)
        if value and LOGIN.fullmatch(value) and value.isalnum()
    ][:2]
    try:
        found = github_logins(candidate) if hosts else []
    except Exception:
        found = []
    for host in list(hosts.values())[:2]:
        logins: list[str] = []
        try:
            logins = github_organizations(
                fetch_document(f"https://{host}/", registrable(host))[0]
            )
        except Exception:
            pass  # Homepage unavailable; organization name guesses are still verified below.
        for login in list(dict.fromkeys([*logins, *found, *guesses]))[:6]:
            try:
                site = github_website(login)
            except Exception:
                continue
            if not site:
                continue
            for parent, child in ((bare(site), bare(host)), (bare(host), bare(site))):
                if (
                    "." in parent
                    and domain_names_vendor(candidate, parent)
                    and host_belongs(parent, child)
                ):
                    return parent
    return None


def public_target(url: str, allow_query: bool = False) -> tuple[str, str, str]:
    parsed = urlsplit(url)
    if (
        parsed.scheme != "https"
        or not parsed.hostname
        or parsed.username
        or parsed.password
        or parsed.port not in (None, 443)
        or (parsed.query and not allow_query)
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
    path = (parsed.path or "/") + (f"?{parsed.query}" if parsed.query else "")
    return host, addresses[0], path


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


def inflate(body: bytes, limit: int) -> bytes:
    """Decompress gzip within the same byte limit as an uncompressed page."""
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        content = decoder.decompress(body, limit + 1)
    except zlib.error:
        raise ValueError("Invalid compressed response") from None
    if len(content) > limit or decoder.unconsumed_tail:
        raise ValueError("Page exceeds retrieval limit")
    return content


def _request(
    url: str,
    limit: int = MAX_BYTES,
    accept: str = "text/html,text/plain,text/markdown",
    allow_query: bool = False,
) -> tuple[int, str, bytes]:
    deadline = time.monotonic() + float(LIMITS.page_timeout_seconds)
    host, address, path = public_target(url, True) if allow_query else public_target(url)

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
                "Accept-Encoding": "gzip",
                "Accept": accept,
            },
        )
        connection.sock.settimeout(remaining())
        response = connection.getresponse()
        if response.status in REDIRECT_STATUSES:
            # The caller decides whether the target is allowed; its text is returned in
            # the content-type slot and no body is read.
            return response.status, response.getheader("Location", ""), b""
        encoding = response.getheader("Content-Encoding", "identity").casefold()
        if encoding not in ("identity", "gzip"):
            raise ValueError(f"Unsupported content encoding: {encoding[:20]}")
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
        content = inflate(bytes(body), limit) if encoding == "gzip" else bytes(body)
        return response.status, response.getheader("Content-Type", ""), content
    finally:
        connection.close()
        raw.close()


@dataclass
class Page:
    url: str
    text: str
    content_hash: str
    source_type: SourceType


def _robots(url: str, domain: str | None) -> tuple[int, bytes]:
    """robots.txt for the URL's origin, which may redirect inside the verified domain."""
    robots_url = f"https://{urlsplit(url).netloc}/robots.txt"
    for _ in range(MAX_REDIRECTS + 1):
        status, location, body = _request(robots_url, 64_000)
        if status in REDIRECT_STATUSES and domain:
            target = urljoin(robots_url, location)
            if url_is_official(target, domain):
                robots_url = target
                continue
        return status, body
    return 0, b""


def registrable(host: str) -> str:
    parts = host.casefold().rstrip(".").split(".")
    keep = 3 if len(parts) > 2 and parts[-2] in SECOND_LEVEL else 2
    return ".".join(parts[-keep:])


def fetch_document(
    url: str, official_domain: str | None = None
) -> tuple[str, str, bytes, str]:
    """Robots-checked public GET: (text, content type, raw bytes, final URL).

    Redirects are followed only inside the already-verified domain, at most three times.
    Every hop repeats the full checks: public HTTPS only, DNS and IP pinning, no query
    strings or credentials, and its own origin's robots.txt."""
    public_target(url)
    refused = "Unsupported or unavailable page; redirects are not followed"
    checked: set[str] = set()
    current = url
    for _ in range(MAX_REDIRECTS + 1):
        origin = urlsplit(current).netloc
        if origin not in checked:
            status, robots = _robots(current, official_domain)
            if status == 200:
                rules = RobotFileParser()
                rules.parse(robots.decode("utf-8", "replace").splitlines())
                if (
                    not rules.can_fetch(USER_AGENT, current)
                    or rules.crawl_delay(USER_AGENT)
                    or rules.request_rate(USER_AGENT)
                ):
                    raise ValueError("Robots policy blocks this fetch")
            elif status != 404:
                raise ValueError("Robots policy could not be checked")
            checked.add(origin)
        status, content_type, raw = _request(current)
        if status in REDIRECT_STATUSES:
            target = urljoin(current, content_type)
            if not official_domain or not url_is_official(target, official_domain):
                raise ValueError(refused)
            public_target(target)
            current = target
            continue
        if status != 200 or not content_type.startswith(
            ("text/html", "text/plain", "text/markdown")
        ):
            raise ValueError(refused)
        return raw.decode("utf-8", "replace"), content_type, raw, current
    raise ValueError("Too many redirects")


def fetch_page(url: str, official_domain: str | None) -> Page:
    text, content_type, raw, final = fetch_document(url, official_domain)
    parsed = urlsplit(final)
    if content_type.startswith("text/html"):
        text = visible_text(text)
    if not text.strip():
        raise ValueError("No readable source text")
    source_type: SourceType = "independent"
    if official_domain and parsed.hostname and url_is_official(final, official_domain):
        source_type = "official_documentation"
    elif parsed.hostname in ("reddit.com", "www.reddit.com", "news.ycombinator.com"):
        source_type = "community"
    return Page(final, text, hashlib.sha256(raw).hexdigest(), source_type)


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
                    if len(text) > 60000:
                        raise SearchUnavailable("The search response was too large.")
                    urls = re.findall(r"(?m)^URL: (https://[^\s]+)", text)
                    return list(dict.fromkeys(urls))[:5]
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
