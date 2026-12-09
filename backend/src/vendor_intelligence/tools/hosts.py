"""Which hosts and URLs belong to a verified vendor domain."""

from urllib.parse import urlsplit

SECOND_LEVEL = {"co", "com", "org", "net", "ac", "gov", "edu"}

# Domains whose subdomains belong to unrelated parties. Trust never extends to siblings.
SHARED_HOSTING = (
    "github.io", "gitlab.io", "githubusercontent.com", "vercel.app", "netlify.app",
    "pages.dev", "workers.dev", "herokuapp.com", "onrender.com", "fly.dev", "readthedocs.io",
    "gitbook.io", "notion.site", "medium.com", "wordpress.com", "blogspot.com", "substack.com",
    "web.app", "firebaseapp.com", "azurewebsites.net", "cloudfront.net", "amazonaws.com",
    "github.com", "ngrok.io",
)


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


def registrable(host: str) -> str:
    parts = host.casefold().rstrip(".").split(".")
    keep = 3 if len(parts) > 2 and parts[-2] in SECOND_LEVEL else 2
    return ".".join(parts[-keep:])
