"""Buyer-named options, product and company domains, and very large pages."""

import asyncio
import gzip

import pytest
from test_research_workflow import Model, Sources, intake

from vendor_intelligence.agents.lead import honour_named
from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.contracts import Candidate
from vendor_intelligence.domain.intake import Brief, BriefItem, verify_brief
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.tools import search as search_module
from vendor_intelligence.tools.fetch import Page, inflate
from vendor_intelligence.tools.search import ResearchSources


def candidate(key, name, vendor=None):
    return Candidate(id=key, name=name, vendor=vendor or name, query=f"{name} docs")


def test_two_or_more_named_options_are_the_comparison_whatever_the_lead_chose():
    lead_chose = [
        candidate("c1", "Auth0", "Okta"),
        candidate("c2", "Firebase Authentication", "Google"),
    ]
    chosen = honour_named(lead_chose, ["Clerk", "Auth0", "Supabase Auth"])
    assert [item.name for item in chosen] == ["Clerk", "Auth0", "Supabase Auth"]
    assert chosen[1] is lead_chose[0]  # the lead's own entry for a named option is kept
    assert [item.id for item in chosen] == ["clerk", "c1", "supabase-auth"]


def test_one_named_option_keeps_the_leads_other_choices():
    lead_chose = [candidate("c1", "Auth0", "Okta"), candidate("c2", "Firebase", "Google")]
    chosen = honour_named(lead_chose, ["Clerk"])
    assert [item.name for item in chosen] == ["Clerk", "Auth0", "Firebase"]
    assert honour_named(lead_chose, []) == lead_chose  # nothing named: the lead decides


def test_a_named_option_matches_by_product_or_company_name_in_any_case():
    lead_chose = [candidate("c1", "Auth0", "Okta"), candidate("c2", "Firebase Authentication")]
    assert honour_named(lead_chose, ["auth0", "okta"])[0] is lead_chose[0]
    assert [item.name for item in honour_named(lead_chose, ["firebase", "Auth0"])] == [
        "Firebase Authentication",
        "Auth0",
    ]


def brief_with(names):
    return Brief(
        items=[
            BriefItem(
                topic="Login",
                understanding="Google login",
                kind="constraint",
                source_index=0,
                source_quote="google login",
            )
        ],
        named_options=names,
    )


def test_only_names_the_user_wrote_stay_in_the_brief():
    said = [ChatMessage(role="user", content="clerk, auth0 or supabase auth, google login")]
    brief = brief_with(["Clerk", " auth0 ", "Firebase", "", "Clerk"])
    verify_brief(brief, said)
    assert brief.named_options == ["Clerk", "auth0"]  # Firebase was never written; no repeats
    assistant = [
        ChatMessage(role="user", content="google login"),
        ChatMessage(role="assistant", content="Try Okta"),
    ]
    other = brief_with(["Okta"])
    verify_brief(other, assistant)
    assert other.named_options == []  # the assistant's words are not the user's


def test_the_plan_researches_the_named_options_not_the_leads_own_picks():
    state = intake()
    state.brief.named_options = ["Clerk", "Beta Auth"]

    async def run():
        context = ResearchContext(Model(), Sources())
        result = await research_graph.ainvoke({"intake": state, "bundles": []}, context=context)
        return [item.name for item in result["report"].candidates]

    assert asyncio.run(run()) == ["Clerk", "Beta Auth"]


def test_a_gzip_page_over_the_limit_is_cut_not_refused_when_the_caller_can_say_so():
    packed = gzip.compress(b"a" * 5000)
    with pytest.raises(ValueError, match="retrieval limit"):
        inflate(packed, 1000)
    cut: list[bool] = []
    content = inflate(packed, 1000, cut)
    assert content == b"a" * 1000 and cut == [True]
    cut = []
    assert inflate(packed, 10_000, cut) == b"a" * 5000 and cut == []


def test_a_cut_page_is_read_and_the_run_says_only_its_start_was_used():
    class BigPage(Sources):
        async def fetch(self, url, name):
            return Page(url, "Self-hosting is supported.", "a" * 64, "official_documentation", True)

    async def run():
        context = ResearchContext(Model(), BigPage())
        result = await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)
        return result["report"]

    report = asyncio.run(run())
    assert any("only its first part was read" in item for item in report.limitations)
    assert report.evidence  # the part that was read still counts


@pytest.fixture
def sources(monkeypatch):
    """Search that answers per site: restriction, and identity checks that pass for two domains."""
    asked: list[str] = []

    async def exa(self, query):
        asked.append(query)
        if "official website" in query:
            return ["https://auth0.com/", "https://www.okta.com/"]
        if "site:auth0.com" in query:
            return ["https://auth0.com/pricing", "https://elsewhere.example/auth0"]
        if "site:okta.com" in query:
            return ["https://www.okta.com/pricing", "https://auth0.com/pricing"]
        return []

    def verify(name, urls):
        domain = {"Auth0": "auth0.com", "Okta": "okta.com"}.get(name)
        return domain, domain and name.casefold()

    monkeypatch.setattr(ResearchSources, "_exa", exa)
    monkeypatch.setattr(search_module, "verify_identity", verify)
    return ResearchSources(), asked


def test_a_product_and_its_company_are_each_verified_and_both_searched(sources):
    found, asked = sources
    found.known_as("Okta", "Auth0", "okta")  # the company, its product, and a repeat
    urls = asyncio.run(found.search("pricing", "Okta"))
    assert urls == [
        "https://www.okta.com/pricing",
        "https://auth0.com/pricing",
    ]  # the off-domain hit is dropped, the duplicate is merged
    assert found.verified_domains == {"okta": "okta.com, auth0.com"}
    assert sum("official website" in query for query in asked) == 2
    assert any(query.endswith("site:auth0.com") for query in asked)
    # A second search does not verify again.
    asyncio.run(found.search("security", "Okta"))
    assert sum("official website" in query for query in asked) == 2


def test_a_name_that_verifies_nothing_does_not_hide_the_one_that_does(sources, monkeypatch):
    found, _ = sources
    monkeypatch.setattr(
        search_module,
        "verify_identity",
        lambda name, urls: ("okta.com", "okta") if name == "Okta" else (None, None),
    )
    found.known_as("Okta", "Auth0")
    asyncio.run(found.search("pricing", "Okta"))
    assert found.verified_domains == {"okta": "okta.com"}


def test_fetching_uses_the_domain_the_page_belongs_to(sources, monkeypatch):
    found, _ = sources
    found.known_as("Okta", "Auth0")
    asyncio.run(found.search("pricing", "Okta"))
    used = []

    def fake_fetch(url, domain):
        used.append((url, domain))
        return Page(url, "text", "a" * 64, "official_documentation")

    monkeypatch.setattr(search_module, "fetch_page", fake_fetch)
    asyncio.run(found.fetch("https://auth0.com/pricing", "Okta"))
    asyncio.run(found.fetch("https://www.okta.com/pricing", "Okta"))
    assert used == [
        ("https://auth0.com/pricing", "auth0.com"),
        ("https://www.okta.com/pricing", "okta.com"),
    ]
