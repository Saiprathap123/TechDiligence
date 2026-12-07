import pytest

from vendor_intelligence.research_sources import public_target, visible_text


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
