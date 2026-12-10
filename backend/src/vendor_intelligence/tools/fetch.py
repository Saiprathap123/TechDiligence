"""Public HTTPS retrieval: pinned addresses, robots, same-domain redirects, size and time limits."""

import hashlib
import http.client
import ipaddress
import socket
import ssl
import time
import zlib
from dataclasses import dataclass
from html.parser import HTMLParser
from urllib.parse import urljoin, urlsplit
from urllib.robotparser import RobotFileParser

from vendor_intelligence.domain.contracts import SourceType
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.tools.hosts import url_is_official

USER_AGENT = "TechDiligenceResearch/0.1"


MAX_BYTES = 25_000_000  # a security guard; the pricing pages that matter exceed 2 MB
REDIRECT_STATUSES = (301, 302, 303, 307, 308)
MAX_REDIRECTS = 3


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


def inflate(body: bytes, limit: int, truncated: list[bool] | None = None) -> bytes:
    """Decompress gzip within the same byte limit as an uncompressed page. Past the limit the
    start of the page is kept and `truncated` is set, when the caller can say so; otherwise it is
    refused."""
    decoder = zlib.decompressobj(16 + zlib.MAX_WBITS)
    try:
        content = decoder.decompress(body, limit + 1)
    except zlib.error:
        raise ValueError("Invalid compressed response") from None
    if len(content) > limit or decoder.unconsumed_tail:
        if truncated is None:
            raise ValueError("Page exceeds retrieval limit")
        truncated.append(True)
        content = content[:limit]
    return content


def request(
    url: str,
    limit: int = MAX_BYTES,
    accept: str = "text/html,text/plain,text/markdown",
    allow_query: bool = False,
    truncated: list[bool] | None = None,
) -> tuple[int, str, bytes]:
    """One pinned GET. With `truncated` given, a page over `limit` bytes is cut there and the list
    is appended to, so the caller can read what fits; without it such a page is refused."""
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
                if truncated is None:
                    raise ValueError("Page exceeds retrieval limit")
                truncated.append(True)
                del body[limit:]
                break
            if not chunk:
                break
        content = inflate(bytes(body), limit, truncated) if encoding == "gzip" else bytes(body)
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
    truncated: bool = False  # only the start of a very large page was read


def _robots(url: str, domain: str | None) -> tuple[int, bytes]:
    """robots.txt for the URL's origin, which may redirect inside the verified domain."""
    robots_url = f"https://{urlsplit(url).netloc}/robots.txt"
    for _ in range(MAX_REDIRECTS + 1):
        status, location, body = request(robots_url, 64_000)
        if status in REDIRECT_STATUSES and domain:
            target = urljoin(robots_url, location)
            if url_is_official(target, domain):
                robots_url = target
                continue
        return status, body
    return 0, b""


def fetch_document(
    url: str, official_domain: str | None = None, truncated: list[bool] | None = None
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
        status, content_type, raw = request(current, truncated=truncated)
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
    cut: list[bool] = []
    text, content_type, raw, final = fetch_document(url, official_domain, cut)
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
    return Page(final, text, hashlib.sha256(raw).hexdigest(), source_type, truncated=bool(cut))
