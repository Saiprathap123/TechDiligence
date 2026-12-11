"""Vendor identity: find and verify the official domain at run time."""

import json
import re
from html.parser import HTMLParser
from urllib.parse import quote, urlsplit

from vendor_intelligence.tools import fetch
from vendor_intelligence.tools.fetch import fetch_document
from vendor_intelligence.tools.hosts import SECOND_LEVEL, bare, host_belongs, registrable

GITHUB_RESERVED = {
    "sponsors", "orgs", "features", "about", "pricing", "login", "join", "topics", "marketplace",
    "enterprise", "settings", "explore", "collections", "events", "customer-stories", "readme",
}
LOGIN = re.compile(r"[A-Za-z0-9](?:[A-Za-z0-9-]{0,37}[A-Za-z0-9])?")


NAME_SUFFIXES = ("", "hq", "io", "ai", "app", "labs", "inc", "dev", "cloud", "data")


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
    status, _, body = fetch.request(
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
        status, _, body = fetch.request(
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
    return verify_identity(candidate, search_urls)[0]


def verify_identity(candidate: str, search_urls: list[str]) -> tuple[str | None, str | None]:
    """Accept a vendor domain only if its label is the vendor's name and a GitHub organization
    bearing the vendor's name lists that domain as its website. A search hit alone proves
    nothing; unverifiable identity returns None and findings stay unknown. This is a
    heuristic: it does not defend against a look-alike domain registered with a matching
    GitHub organization, so the verified domain is shown to the user. Returns the domain and the
    GitHub login whose website matched it (the vendor's own organization), or (None, None)."""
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
                    return parent, login
    return None, None
