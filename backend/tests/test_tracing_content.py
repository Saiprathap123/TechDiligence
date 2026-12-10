import asyncio
from contextlib import contextmanager
from uuid import uuid4

import pytest
from test_research_workflow import Model, Sources, intake

from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.observability import tracing
from vendor_intelligence.observability.pricing import cost_of, price_for
from vendor_intelligence.observability.redaction import REDACTED, redact

BEDROCK = "global.anthropic.claude-sonnet-5-5"


# --- prices -------------------------------------------------------------------------------------


def test_cost_is_computed_from_tokens_with_cache_reads_and_writes_priced_separately():
    usage = {
        "input_tokens": 1000,
        "output_tokens": 500,
        "cache_read_input_tokens": 2000,
        "cache_creation_input_tokens": 800,
    }
    cost = cost_of(BEDROCK, usage)
    assert cost is not None
    assert round(cost.input, 6) == 0.002 and round(cost.output, 6) == 0.005
    assert round(cost.cache_read, 6) == 0.0002 and round(cost.cache_write, 6) == 0.002
    assert round(cost.total, 6) == 0.0092


def test_an_unpriced_model_has_no_cost_rather_than_a_guess():
    assert cost_of("openai/gpt-oss-120b", {"input_tokens": 10, "output_tokens": 10}) is None
    assert price_for("something-else") is None


def test_a_price_can_be_added_or_corrected_without_code_and_a_bad_value_changes_nothing(
    monkeypatch,
):
    monkeypatch.setenv("MODEL_PRICES_JSON", '{"gpt-oss-120b": {"input": 0.15, "output": 0.60}}')
    cost = cost_of("openai/gpt-oss-120b", {"input_tokens": 1_000_000, "output_tokens": 1_000_000})
    assert cost is not None and round(cost.total, 2) == 0.75
    assert price_for(BEDROCK)["input"] == 2.0  # the built-in price is still there
    monkeypatch.setenv("MODEL_PRICES_JSON", "{not json")
    assert price_for(BEDROCK)["output"] == 10.0 and price_for("gpt-oss-120b") is None


def test_the_most_specific_price_wins():
    import os

    os.environ["MODEL_PRICES_JSON"] = '{"claude": {"input": 99, "output": 99}}'
    try:
        assert price_for(BEDROCK)["input"] == 2.0  # claude-sonnet-5-5 is longer than claude
    finally:
        del os.environ["MODEL_PRICES_JSON"]


# --- secrets ------------------------------------------------------------------------------------


def test_credential_shaped_text_is_masked_everywhere_in_a_structure():
    data = {
        "msg": "use key AKIAABCDEFGHIJKLMNOP and gsk_abcdefghijklmnopqrstuvwx please",
        "nested": [{"auth": "Authorization: Bearer abcdef1234567890abcdef"}],
        "env": "AWS_SECRET_ACCESS_KEY=wJalrXUtnFEMI/K7MDENG/bPxRfiCYEXAMPLEKEY",
        "jwt": "eyJhbGciOiJIUzI1NiJ9"
        + ".eyJzdWIiOiIxMjM0NTY3ODkwIn0"
        + ".dozjgNryP4J3jVmNHl0w5N_XgL0n3I9PlFUP0THsR8U",
        "langfuse": "sk-lf-1234abcd-5678efgh",
        "number": 5,
        "plain": "Qdrant supports hybrid search.",
    }
    cleaned = redact(data)
    text = str(cleaned)
    for secret in (
        "AKIAABCDEFGHIJKLMNOP",
        "gsk_abcdefghij",
        "abcdef1234567890abcdef",
        "wJalrXUtnFEMI",
        "dozjgNryP4J3",
        "1234abcd-5678efgh",
    ):
        assert secret not in text, secret
    assert cleaned["number"] == 5 and cleaned["plain"] == "Qdrant supports hybrid search."
    assert REDACTED in cleaned["msg"]


# --- what a trace carries -----------------------------------------------------------------------


class FakeObservation:
    def __init__(self, kwargs):
        self.kwargs, self.updates = kwargs, []

    def update(self, **fields):
        self.updates.append(fields)

    def fields(self):
        merged = {}
        for item in self.updates:
            merged.update(item)
        return merged


class FakeClient:
    def __init__(self):
        self.observations = []

    @contextmanager
    def start_as_current_observation(self, **kwargs):
        observation = FakeObservation(kwargs)
        self.observations.append(observation)
        yield observation

    def named(self, name):
        return [o for o in self.observations if o.kwargs["name"] == name]


@pytest.fixture
def langfuse(monkeypatch):
    for key in ("LANGFUSE_PUBLIC_KEY", "LANGFUSE_SECRET_KEY", "LANGFUSE_BASE_URL"):
        monkeypatch.setenv(key, "synthetic")
    monkeypatch.delenv("LANGFUSE_CAPTURE_CONTENT", raising=False)
    monkeypatch.delenv("LANGFUSE_TRACE_GUESTS", raising=False)
    client, attributes = FakeClient(), []

    @contextmanager
    def propagate(**kwargs):
        attributes.append(kwargs)
        yield

    monkeypatch.setattr(tracing, "get_client", lambda: client)
    monkeypatch.setattr(tracing, "propagate_attributes", propagate)
    client.attributes = attributes
    return client


def test_a_call_shows_tokens_and_cost_but_not_its_text_unless_content_is_switched_on(langfuse):
    with tracing.trace_step(uuid4(), "plan", BEDROCK) as step:
        step.update(input_tokens=1000, output_tokens=500, cache_read_input_tokens=2000)
        step.input, step.output = "the user's private text", {"answer": "secret plan"}
    fields = langfuse.named("assessment.plan")[0].fields()
    assert fields["usage_details"] == {
        "input": 1000,
        "output": 500,
        "cache_read_input_tokens": 2000,
        "total": 3500,
    }
    assert round(fields["cost_details"]["total"], 6) == 0.0072
    assert "input" not in fields and "output" not in fields  # off by default


def test_with_content_on_input_and_output_are_sent_masked_and_clipped(langfuse, monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "true")
    monkeypatch.setenv("LANGFUSE_MAX_FIELD_CHARS", "30")
    with tracing.trace_step(uuid4(), "plan", BEDROCK) as step:
        step.update(input_tokens=1, output_tokens=1)
        step.input = [{"role": "user", "content": "x" * 100}]
        step.output = {"ok": True}
    fields = langfuse.named("assessment.plan")[0].fields()
    assert fields["input"][0]["content"].startswith("x" * 30)
    assert "70 more characters" in fields["input"][0]["content"]
    assert fields["output"] == {"ok": True}


def test_a_failed_call_still_reports_what_it_was_given(langfuse, monkeypatch):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "1")
    with pytest.raises(RuntimeError):
        with tracing.trace_step(uuid4(), "plan", BEDROCK) as step:
            step.input = "what it was given"
            step.metadata = {"error_class": "RuntimeError"}
            raise RuntimeError("boom")
    fields = langfuse.named("assessment.plan")[0].fields()
    assert fields["input"] == "what it was given" and fields["metadata"] == {
        "error_class": "RuntimeError"
    }


def test_guests_are_not_exported_unless_that_is_switched_on_and_then_without_a_user_id(
    langfuse, monkeypatch
):
    with tracing.trace_turn(None, uuid4(), BEDROCK):
        with tracing.trace_step(None, "plan", BEDROCK):
            pass
    assert langfuse.observations == []
    monkeypatch.setenv("LANGFUSE_TRACE_GUESTS", "true")
    run = uuid4()
    with tracing.trace_turn(None, run, BEDROCK, tags=("groq",)):
        with tracing.trace_step(None, "plan", BEDROCK):
            pass
    assert [o.kwargs["name"] for o in langfuse.observations] == ["chat.turn", "assessment.plan"]
    attributes = langfuse.attributes[-1]
    assert "user_id" not in attributes and attributes["tags"] == ["groq", "guest"]
    # and outside a turn a guest step still exports nothing
    with tracing.trace_step(None, "later", BEDROCK):
        pass
    assert len(langfuse.observations) == 2


def test_a_turn_trace_carries_the_conversation_as_its_session_and_the_run_totals(
    langfuse, monkeypatch
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "true")
    owner, run, conversation = uuid4(), uuid4(), uuid4()
    with tracing.trace_turn(
        owner,
        run,
        BEDROCK,
        user_input="Compare vector databases",
        conversation_id=conversation,
        version="v11",
        tags=("bedrock",),
    ) as turn:
        turn.finish(output="Here is what I understand", cost_usd=0.0123, input_tokens=100)
    attributes = langfuse.attributes[-1]
    assert attributes["session_id"] == str(conversation) and attributes["user_id"] == str(owner)
    assert attributes["version"] == "v11" and attributes["tags"] == ["bedrock", "signed-in"]
    root = langfuse.named("chat.turn")[0]
    assert root.kwargs["trace_context"] == {"trace_id": run.hex}
    assert root.fields()["input"] == "Compare vector databases"
    assert root.fields()["output"] == "Here is what I understand"
    assert root.fields()["metadata"] == {"cost_usd": 0.0123, "input_tokens": 100}


def test_a_whole_research_run_shows_every_call_with_input_output_tokens_and_cost(
    langfuse, monkeypatch
):
    monkeypatch.setenv("LANGFUSE_CAPTURE_CONTENT", "true")
    monkeypatch.setenv("MODEL_PRICES_JSON", '{"synthetic-model": {"input": 1.0, "output": 2.0}}')
    steps = []

    async def record(entry):
        steps.append(entry)

    async def run():
        context = ResearchContext(Model(), Sources(), record=record, owner=uuid4())
        await research_graph.ainvoke({"intake": intake(), "bundles": []}, context=context)
        return context

    context = asyncio.run(run())
    generations = [o for o in langfuse.observations if o.kwargs.get("as_type") == "generation"]
    assert generations and all("cost_details" in o.fields() for o in generations)
    plan = langfuse.named("assessment.plan")[0].fields()
    assert plan["input"][0]["role"] == "system" and plan["input"][1]["content"]["requirements"]
    assert plan["output"]["candidates"]  # what the lead decided
    first_step = langfuse.named("assessment.researcher_step")[0].fields()
    assert (
        "system" in first_step["input"] and first_step["output"]
    )  # the first step shows its prompt
    later = [
        o.fields()
        for o in langfuse.named("assessment.researcher_step")
        if "system" not in o.fields()["input"]
    ]
    assert later and later[0]["input"]["messages"]  # later steps carry only what is new
    tool = langfuse.named("assessment.tool.search_web")[0].fields()
    assert tool["input"] and tool["output"]  # what the agent asked for and what came back
    # the cost the trace shows is the cost recorded per call and summed for the run
    per_call = sum(item["cost_usd"] for item in steps if item.get("cost_usd") is not None)
    shown = sum(o.fields()["cost_details"]["total"] for o in generations)
    assert per_call > 0 and round(per_call, 5) == round(shown, 5) == round(context.cost_usd, 5)


def test_only_spans_made_by_our_own_client_are_exported():
    from types import SimpleNamespace

    def span(scope):
        return SimpleNamespace(instrumentation_scope=SimpleNamespace(name=scope))

    assert tracing.exports_only_our_spans(span("langfuse-sdk"))
    assert not tracing.exports_only_our_spans(span("anthropic"))  # the SDK's own request span
    assert not tracing.exports_only_our_spans(SimpleNamespace(instrumentation_scope=None))
