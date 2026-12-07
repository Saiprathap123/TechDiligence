import pytest

from vendor_intelligence.research_sources import public_target, visible_text


def test_official_source_identity_excludes_unrelated_or_spoofed_publishers():
    from vendor_intelligence.research_sources import source_matches_candidate

    assert source_matches_candidate("https://opentelemetry.io/docs/", "OpenTelemetry")
    assert not source_matches_candidate("https://telemetry.dev/otlp", "OpenTelemetry")
    assert not source_matches_candidate(
        "https://opentelemetry.io.attacker.example/", "OpenTelemetry"
    )
    assert source_matches_candidate("https://docs.datadoghq.com/llm_observability/", "Datadog")
    assert not source_matches_candidate("https://token@docs.datadoghq.com/", "Datadog")
    assert not source_matches_candidate("https://docs.datadoghq.com/?token=private", "Datadog")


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
    from vendor_intelligence.research_sources import fetch_page

    calls = []
    monkeypatch.setattr(
        "vendor_intelligence.research_sources.public_target",
        lambda url: ("example.com", "93.184.216.34", "/docs"),
    )

    def request(url, *args):
        calls.append(url)
        return 200, "text/plain", b"User-agent: *\nDisallow: /"

    monkeypatch.setattr("vendor_intelligence.research_sources._request", request)
    with pytest.raises(ValueError, match="Robots"):
        fetch_page("https://example.com/docs", "Example")
    assert calls == ["https://example.com/robots.txt"]


def test_redirect_is_not_followed(monkeypatch):
    from vendor_intelligence.research_sources import fetch_page

    calls = []
    monkeypatch.setattr(
        "vendor_intelligence.research_sources.public_target",
        lambda url: ("example.com", "93.184.216.34", "/docs"),
    )

    def request(url, *args):
        calls.append(url)
        return (404, "text/plain", b"") if url.endswith("robots.txt") else (302, "", b"")

    monkeypatch.setattr("vendor_intelligence.research_sources._request", request)
    with pytest.raises(ValueError, match="redirects"):
        fetch_page("https://example.com/docs", "Example")
    assert len(calls) == 2
