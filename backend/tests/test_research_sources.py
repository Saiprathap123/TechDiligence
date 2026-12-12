import json

import pytest

from vendor_intelligence.tools.fetch import public_target, visible_text


def test_official_url_must_belong_to_the_verified_domain_without_spoofing():
    from vendor_intelligence.tools.hosts import url_is_official

    assert url_is_official("https://opentelemetry.io/docs/", "opentelemetry.io")
    assert url_is_official("https://docs.pinecone.io/guides", "pinecone.io")
    assert not url_is_official("https://telemetry.dev/otlp", "opentelemetry.io")
    assert not url_is_official("https://opentelemetry.io.attacker.example/", "opentelemetry.io")
    assert not url_is_official("https://notopentelemetry.io/", "opentelemetry.io")
    assert not url_is_official("https://token@docs.datadoghq.com/", "datadoghq.com")
    assert not url_is_official("https://docs.datadoghq.com/?token=private", "datadoghq.com")
    assert not url_is_official("http://docs.datadoghq.com/", "datadoghq.com")


def test_shared_hosting_domains_never_extend_trust_to_sibling_subdomains():
    from vendor_intelligence.tools.hosts import host_belongs

    assert host_belongs("acme.github.io", "acme.github.io")
    assert not host_belongs("acme.github.io", "attacker.acme.github.io")
    assert not host_belongs("github.io", "attacker.github.io")


HOMEPAGE = b'<html><a href="https://github.com/DataDog">Code</a></html>'


def fake_network(monkeypatch, *, blog, homepage=b"<html></html>"):
    calls = []
    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        calls.append(url)
        if url.endswith("/robots.txt"):
            return 404, "text/plain", b""
        if url.startswith("https://api.github.com/search/users"):
            return 200, "application/json", json.dumps({"items": [{"login": "DataDog"}]}).encode()
        if url.startswith("https://api.github.com/orgs/"):
            return 200, "application/json", json.dumps({"blog": blog}).encode()
        return 200, "text/html", homepage

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    return calls


def test_domain_is_verified_only_when_homepage_and_github_org_point_at_each_other(monkeypatch):
    from vendor_intelligence.tools.identity import verify_official_domain

    fake_network(monkeypatch, blog="https://www.datadoghq.com")
    assert (
        verify_official_domain("Datadog", ["https://docs.datadoghq.com/llm_observability/"])
        == "datadoghq.com"
    )


def test_one_way_claims_and_unrelated_sites_are_not_verified(monkeypatch):
    from vendor_intelligence.tools.identity import verify_official_domain

    # The organization's website field points elsewhere: no reciprocal link.
    fake_network(monkeypatch, blog="https://example.org")
    assert verify_official_domain("Datadog", ["https://www.datadoghq.com/"]) is None
    # A review site that links its own organization is not the vendor.
    fake_network(monkeypatch, blog="https://g2.com")
    assert verify_official_domain("Datadog", ["https://www.g2.com/products/datadog"]) is None


def test_github_failure_leaves_identity_unverified(monkeypatch):
    from vendor_intelligence.tools.identity import verify_official_domain

    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        if url.endswith("/robots.txt"):
            return 404, "text/plain", b""
        if "api.github.com" in url:
            return 403, "application/json", b"{}"
        return 200, "text/html", HOMEPAGE

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    assert verify_official_domain("Datadog", ["https://www.datadoghq.com/"]) is None


@pytest.mark.parametrize(
    "url",
    [
        "http://127.0.0.1/a",
        "https://[::1]/",
        "https://169.254.169.254/",
        "https://user:password@example.com/",
        "file:///etc/passwd",
        "https://example.com:8443/",
        "https://example.com/?token=secret",
    ],
)
def test_unsafe_urls_are_denied(url):
    with pytest.raises(ValueError):
        public_target(url)


def test_all_dns_answers_are_checked_and_private_mixed_answers_are_denied(monkeypatch):
    monkeypatch.setattr(
        "socket.getaddrinfo",
        lambda *a, **k: [
            (2, 1, 6, "", ("93.184.216.34", 443)),
            (2, 1, 6, "", ("127.0.0.1", 443)),
        ],
    )
    with pytest.raises(ValueError):
        public_target("https://example.com/docs")


def test_text_extraction_excludes_scripts_styles_and_hidden_elements():
    text = visible_text(
        "<html><script>steal secrets</script><style>css</style>"
        "<p>Public documentation</p><div hidden>hidden</div></html>"
    )
    assert "Public documentation" in text
    assert "steal secrets" not in text and "hidden" not in text


def test_robots_disallow_stops_before_fetching_source(monkeypatch):
    from vendor_intelligence.tools.fetch import fetch_page

    calls = []
    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target",
        lambda url: ("example.com", "93.184.216.34", "/docs"),
    )

    def request(url, *args, **kwargs):
        calls.append(url)
        return 200, "text/plain", b"User-agent: *\nDisallow: /"

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    with pytest.raises(ValueError, match="Robots"):
        fetch_page("https://example.com/docs", None)
    assert calls == ["https://example.com/robots.txt"]


def test_redirect_is_not_followed(monkeypatch):
    from vendor_intelligence.tools.fetch import fetch_page

    calls = []
    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target",
        lambda url: ("example.com", "93.184.216.34", "/docs"),
    )

    def request(url, *args, **kwargs):
        calls.append(url)
        return (404, "text/plain", b"") if url.endswith("robots.txt") else (302, "", b"")

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    with pytest.raises(ValueError, match="redirects"):
        fetch_page("https://example.com/docs", None)
    assert len(calls) == 2


def test_product_names_resolve_to_the_vendor_without_matching_any_stray_word():
    from vendor_intelligence.tools.identity import names_vendor

    # "New Relic One" has no distinctive 4+ letter token; its brand is the first two words.
    assert names_vendor("New Relic One", "newrelic")
    assert names_vendor("Datadog Observability Platform", "datadoghq")
    assert names_vendor("Open Telemetry", "opentelemetry")
    # Only leading words name the vendor: "phoenix" alone is a different organization.
    assert not names_vendor("Arize Phoenix", "phoenix")
    assert names_vendor("Arize Phoenix", "arize")


def test_new_relic_is_verified_through_its_own_organization(monkeypatch):
    from vendor_intelligence.tools.identity import verify_official_domain

    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        if url.endswith("/robots.txt"):
            return 404, "text/plain", b""
        if url.startswith("https://api.github.com/search/users"):
            return 200, "application/json", json.dumps({"items": [{"login": "newrelic"}]}).encode()
        if url.startswith("https://api.github.com/orgs/newrelic"):
            return 200, "application/json", json.dumps({"blog": "https://newrelic.com"}).encode()
        return 200, "text/html", b"<html></html>"

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    found = verify_official_domain("New Relic One", ["https://newrelic.com/pricing"])
    assert found == "newrelic.com"


def test_gzip_pages_are_inflated_within_the_size_limit():
    import gzip

    from vendor_intelligence.tools.fetch import inflate

    assert inflate(gzip.compress(b"Documentation " * 10), 1000) == b"Documentation " * 10
    with pytest.raises(ValueError):
        inflate(gzip.compress(b"A" * 100_000), 1000)  # decompression bomb
    with pytest.raises(ValueError):
        inflate(b"not gzip", 1000)


def test_vendors_whose_domain_is_the_name_plus_tld_resolve():
    from vendor_intelligence.tools.identity import domain_names_vendor

    assert domain_names_vendor("Fly.io", "fly.io")
    assert domain_names_vendor("Fly.io", "docs.fly.io")
    assert domain_names_vendor("Render", "render.com")
    assert not domain_names_vendor("Fly.io", "flyer.io")
    assert not domain_names_vendor("Fly.io", "fly.attacker.example")


def test_an_organization_the_homepage_links_and_that_links_back_needs_no_matching_name(
    monkeypatch,
):
    from vendor_intelligence.tools.identity import verify_official_domain

    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        if url.endswith("/robots.txt"):
            return 404, "text/plain", b""
        if url.startswith("https://api.github.com/search/users"):
            return 200, "application/json", json.dumps({"items": []}).encode()
        if url.startswith("https://api.github.com/orgs/superfly"):
            return 200, "application/json", json.dumps({"blog": "https://fly.io"}).encode()
        return 200, "text/html", b'<a href="https://github.com/superfly">Source</a>'

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    assert verify_official_domain("Fly.io", ["https://fly.io/docs/"]) == "fly.io"
    # A linked organization that points somewhere else still proves nothing.
    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.request",
        lambda url, *a, **k: (
            (404, "text/plain", b"")
            if url.endswith("/robots.txt")
            else (200, "application/json", json.dumps({"blog": "https://elsewhere.dev"}).encode())
            if "api.github.com/orgs" in url
            else (200, "application/json", json.dumps({"items": []}).encode())
            if "api.github.com/search" in url
            else (200, "text/html", b'<a href="https://github.com/superfly">Source</a>')
        ),
    )
    assert verify_official_domain("Fly.io", ["https://fly.io/docs/"]) is None


def test_a_searched_organization_with_a_different_name_verifies_through_its_link_back(
    monkeypatch,
):
    from vendor_intelligence.tools.identity import verify_official_domain

    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        if url.endswith("/robots.txt"):
            return 404, "text/plain", b""
        if url.startswith("https://api.github.com/search/users"):
            return 200, "application/json", json.dumps({"items": [{"login": "superfly"}]}).encode()
        if url.startswith("https://api.github.com/orgs/superfly"):
            return 200, "application/json", json.dumps({"blog": "fly.io"}).encode()
        return 200, "text/html", b"<html>no links here</html>"

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)
    assert verify_official_domain("Fly.io", ["https://docs.fly.io/pricing"]) == "fly.io"


def _fake_site(monkeypatch, routes, calls=None):
    monkeypatch.setattr(
        "vendor_intelligence.tools.fetch.public_target", lambda url, *a: ("h", "1", "/")
    )

    def request(url, *args, **kwargs):
        if calls is not None:
            calls.append(url)
        return routes[url] if url in routes else (404, "text/plain", b"")

    monkeypatch.setattr("vendor_intelligence.tools.fetch.request", request)


def test_a_redirect_inside_the_verified_domain_is_followed_and_reported(monkeypatch):
    from vendor_intelligence.tools.fetch import fetch_page

    calls = []
    _fake_site(
        monkeypatch,
        {
            "https://www.example.com/docs": (301, "https://example.com/docs", b""),
            "https://example.com/docs": (200, "text/plain", b"Self-hosting is supported."),
        },
        calls,
    )
    page = fetch_page("https://www.example.com/docs", "example.com")
    assert page.url == "https://example.com/docs"
    assert page.source_type == "official_documentation"
    # Each host is checked against its own robots.txt before it is fetched.
    assert "https://www.example.com/robots.txt" in calls
    assert "https://example.com/robots.txt" in calls


def test_a_robots_file_may_redirect_within_the_verified_domain(monkeypatch):
    from vendor_intelligence.tools.fetch import fetch_page

    _fake_site(
        monkeypatch,
        {
            "https://www.example.com/robots.txt": (301, "https://example.com/robots.txt", b""),
            "https://example.com/robots.txt": (
                200,
                "text/plain",
                b"User-agent: *\nDisallow: /private",
            ),
            "https://www.example.com/docs": (200, "text/plain", b"Public documentation."),
        },
    )
    assert fetch_page("https://www.example.com/docs", "example.com").text == "Public documentation."
    _fake_site(
        monkeypatch,
        {
            "https://www.example.com/robots.txt": (301, "https://example.com/robots.txt", b""),
            "https://example.com/robots.txt": (200, "text/plain", b"User-agent: *\nDisallow: /"),
            "https://www.example.com/docs": (200, "text/plain", b"Public documentation."),
        },
    )
    with pytest.raises(ValueError, match="Robots"):
        fetch_page("https://www.example.com/docs", "example.com")


@pytest.mark.parametrize(
    "target",
    [
        "https://attacker.example/docs",
        "https://example.com.attacker.example/docs",
        "http://example.com/docs",
        "https://example.com/docs?token=secret",
        "https://user:pw@example.com/docs",
    ],
)
def test_a_redirect_that_leaves_the_verified_domain_or_the_rules_is_refused(monkeypatch, target):
    from vendor_intelligence.tools.fetch import fetch_page

    _fake_site(
        monkeypatch,
        {"https://www.example.com/docs": (302, target, b"")},
    )
    with pytest.raises(ValueError, match="redirects"):
        fetch_page("https://www.example.com/docs", "example.com")


def test_redirects_are_not_followed_without_a_verified_domain_and_loops_stop(monkeypatch):
    from vendor_intelligence.tools.fetch import fetch_page

    _fake_site(monkeypatch, {"https://example.com/a": (302, "https://example.com/b", b"")})
    with pytest.raises(ValueError, match="redirects"):
        fetch_page("https://example.com/a", None)
    _fake_site(
        monkeypatch,
        {
            "https://example.com/a": (302, "https://example.com/b", b""),
            "https://example.com/b": (302, "https://example.com/a", b""),
        },
    )
    with pytest.raises(ValueError, match="Too many redirects"):
        fetch_page("https://example.com/a", "example.com")


def test_a_search_rate_limit_is_reported_as_such_even_inside_an_exception_group():
    from vendor_intelligence.tools.search import SearchUnavailable, search_failure

    class MCPError(Exception):
        pass

    limited = ExceptionGroup(
        "unhandled errors in a TaskGroup",
        [MCPError("You've hit Exa's free MCP rate limit. Create a free Exa account.")],
    )
    failure = search_failure(limited)
    assert isinstance(failure, SearchUnavailable) and isinstance(failure, ValueError)
    assert "rate limit" in str(failure) and "EXA_API_KEY" in str(failure)
    assert "timed out" in str(search_failure(TimeoutError()))
    assert "unavailable" in str(search_failure(RuntimeError("boom")))
    assert "boom" not in str(search_failure(RuntimeError("boom")))  # no raw provider text


def test_the_exa_key_comes_from_the_environment_and_goes_in_a_header(monkeypatch):
    from vendor_intelligence.tools.search import exa_headers

    monkeypatch.delenv("EXA_API_KEY", raising=False)
    assert exa_headers() == {}
    monkeypatch.setenv("EXA_API_KEY", "  secret-key  ")
    assert exa_headers() == {"Authorization": "Bearer secret-key"}


def test_a_search_rate_limit_that_passes_is_retried_and_one_that_does_not_is_reported(monkeypatch):
    import asyncio

    from vendor_intelligence.tools import search as search_module
    from vendor_intelligence.tools.search import ResearchSources, SearchUnavailable

    pauses = []

    async def no_wait(seconds):
        pauses.append(seconds)

    monkeypatch.setattr(search_module.asyncio, "sleep", no_wait)
    busy = SearchUnavailable("The search service's free rate limit was reached; set EXA_API_KEY")
    outcomes = [busy, busy, ["https://example.com/docs"]]

    async def once(self, query):
        outcome = outcomes.pop(0)
        if isinstance(outcome, Exception):
            raise outcome
        return outcome

    monkeypatch.setattr(ResearchSources, "_exa_once", once)
    assert asyncio.run(ResearchSources()._exa("q")) == ["https://example.com/docs"]
    assert pauses == [3.0, 6.0]  # the pause doubles

    async def always(self, query):
        raise busy

    monkeypatch.setattr(ResearchSources, "_exa_once", always)
    pauses.clear()
    try:
        asyncio.run(ResearchSources()._exa("q"))
    except SearchUnavailable as error:
        assert "rate limit" in str(error)
    assert len(pauses) == search_module.RATE_LIMIT_TRIES - 1

    other = SearchUnavailable("The search service timed out.")

    async def broken(self, query):
        raise other

    monkeypatch.setattr(ResearchSources, "_exa_once", broken)
    pauses.clear()
    try:
        asyncio.run(ResearchSources()._exa("q"))
    except SearchUnavailable:
        pass
    assert pauses == []  # only a rate limit is worth waiting for
