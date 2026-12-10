import asyncio
from uuid import uuid4

from test_exports import make_report

from vendor_intelligence.agents.chat import NO_REPORT, UNVERIFIED, ChatContext, chat_graph
from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.contracts import SynthesisCheck
from vendor_intelligence.domain.followup import (
    ReportAnswer,
    check_answer,
    citation_marks,
    report_digest,
    report_hash,
    trusted_report,
)
from vendor_intelligence.domain.intake import (
    Brief,
    BriefItem,
    IntakeState,
    UnderstandingDecision,
    apply_decision,
)
from vendor_intelligence.domain.session import changes_since, summarize_run
from vendor_intelligence.graph.state import ResearchContext


def answer(kind="about_report", text="Alpha can be self-hosted.", refs=("a/r1",), gaps=()):
    return ReportAnswer(kind=kind, answer=text, finding_refs=list(refs), gaps=list(gaps))


def brief():
    return Brief(
        items=[
            BriefItem(
                topic="Hosting",
                understanding="Must support self-hosting",
                kind="constraint",
                source_index=0,
                source_quote="self-hosting",
            )
        ]
    )


def session(report, phase="report_review", with_hash=True):
    return IntakeState(
        brief_id=uuid4(),
        phase=phase,
        brief=brief(),
        report_id=report.id,
        report_hash=report_hash(report) if with_hash else None,
        runs=[summarize_run(report, 1)],
    )


# --- run summaries and what changed -------------------------------------------------------


def test_a_run_summary_keeps_every_cell_and_names_what_is_still_open():
    summary = summarize_run(make_report(), 1)
    assert summary.candidates == ["Alpha", "Beta"]
    assert summary.requirements == ["Self-hosting (constraint)", "SSO (preference)"]
    assert summary.cells["Alpha / Self-hosting"] == "met"
    assert summary.cells["Beta / Self-hosting"] == "unmet"
    assert summary.open_items == ["Alpha / SSO", "Beta / SSO"]
    assert summary.costs == ["Alpha Cloud: $45.00/month (within cap: yes)"]
    assert summary.preferred == "Alpha" and summary.decision == "conditional"


def test_a_summary_is_not_cut_to_a_size():
    report = make_report(limitations=["x" * 20000])
    # the long text is not part of the summary, and nothing in it is truncated
    assert len(summarize_run(report, 1).model_dump_json()) < 2000
    assert summarize_run(report, 1).rationale == report.recommendation.rationale


def test_changes_since_lists_moved_new_and_gone_cells_and_a_changed_decision():
    before = summarize_run(make_report(), 1)
    after_report = make_report(decision="abstain")
    after_report.findings[1] = after_report.findings[1].model_copy(update={"verdict": "met"})
    lines = changes_since(before, after_report)
    assert "Alpha / SSO: unknown before, met now." in lines
    assert any(
        line.startswith("Decision: conditional (Alpha) before, abstain (Alpha) now")
        for line in lines
    )
    assert changes_since(before, make_report()) == []


def test_a_revised_brief_keeps_the_runs_and_accepting_marks_the_last_one():
    report = make_report()
    state = session(report)
    revised = UnderstandingDecision(intent="respond", brief=brief(), reply="Updated.")
    _, snapshot = apply_decision(
        revised, state, [ChatMessage(role="user", content="Must support self-hosting please")]
    )
    assert snapshot is not None and snapshot.phase == "awaiting_confirmation"
    assert snapshot.runs == state.runs and snapshot.report_id is None
    confirm = UnderstandingDecision(intent="confirm", brief=None, reply="")
    _, accepted = apply_decision(confirm, state, [])
    assert accepted is not None and accepted.phase == "completed" and accepted.runs[-1].accepted


# --- the report a guest sends back ---------------------------------------------------------


def test_a_guests_report_is_trusted_only_if_it_is_the_one_the_signed_state_names():
    report = make_report()
    state = session(report)
    raw = report.model_dump(mode="json")
    assert trusted_report(raw, state) is not None
    tampered = {**raw, "limitations": ["changed"]}
    assert trusted_report(tampered, state) is None
    assert trusted_report(raw, session(report, with_hash=False)) is None
    assert trusted_report(raw, None) is None and trusted_report(None, state) is None
    assert trusted_report({"id": "nope"}, state) is None
    assert report_hash(report) == report_hash(make_report(id=report.id, brief_id=report.brief_id))


# --- what an answer may rest on ------------------------------------------------------------


def test_the_digest_names_vendors_and_numbers_each_source_like_the_report_does():
    digest = report_digest(make_report())
    first = digest["findings"][0]
    assert (first["vendor"], first["requirement"], first["ref"]) == (
        "Alpha",
        "Self-hosting",
        "a/r1",
    )
    assert first["evidence"][0]["source_number"] == 1
    assert digest["preferred_vendor"] == "Alpha" and digest["costs"][0]["monthly_usd"] == 45.0
    assert digest["earlier_comparisons"] == []


def test_an_answer_must_cite_real_findings_when_it_speaks_about_the_report():
    report = make_report()
    assert check_answer(answer(), report) is None
    assert "not in the report" in (check_answer(answer(refs=("a/r9",)), report) or "")
    assert "must cite" in (check_answer(answer(refs=()), report) or "")
    assert check_answer(answer("about_concepts", "Unknown means no evidence.", ()), report) is None
    assert "not cover" in (check_answer(answer("not_covered", "No.", (), ()), report) or "")
    assert check_answer(answer("not_covered", "No.", (), ("SOC 2",)), report) is None
    assert check_answer(answer("about_earlier_run", "Before, SSO was unknown.", ()), report) is None


def test_the_answer_carries_the_reports_own_source_numbers():
    assert citation_marks(answer(refs=("a/r1", "b/r1")), make_report()) == "[1][2]"
    assert citation_marks(answer("about_concepts", "x", ()), make_report()) == ""


# --- the answer step in the chat graph -----------------------------------------------------


class Provider:
    """Understands every message as a plain question; answers and checks are scripted."""

    model = "synthetic-model"
    provider_name = "synthetic"

    def __init__(self, decision=None, proposals=None, checks=None):
        self.decision = decision or UnderstandingDecision(intent="respond", brief=None, reply="")
        self.proposals = list(proposals or [])
        self.checks = list(checks or [])
        self.asked = []

    async def understand(self, messages, state):
        return self.decision, {"input_tokens": 1, "output_tokens": 1}

    async def generate(self, task, data, schema):
        self.asked.append((task, data))
        if task == "answer_question":
            return self.proposals.pop(0), {"input_tokens": 5, "output_tokens": 5}
        if task == "verify_answer":
            return self.checks.pop(0), {"input_tokens": 2, "output_tokens": 2}
        raise AssertionError(task)


def ask(provider, report, state, text="Why Alpha?"):
    async def run():
        events = []
        async for event in chat_graph.astream(
            {
                "messages": [ChatMessage(role="user", content=text)],
                "intake": state,
                "report": report,
            },
            context=ChatContext(provider, ResearchContext(provider)),
            stream_mode="custom",
        ):
            events.append(event)
        return events

    events = asyncio.run(run())
    return "".join(e["text"] for e in events if e.get("type") == "delta"), events


def faithful():
    return SynthesisCheck(reason="Every statement is in the report.", faithful=True)


def test_a_question_about_the_report_is_answered_from_it_with_its_source_numbers():
    report = make_report()
    provider = Provider(proposals=[answer()], checks=[faithful()])
    text, events = ask(provider, report, session(report))
    assert text == "Alpha can be self-hosted. [1]"
    tasks = [task for task, _ in provider.asked]
    assert tasks == ["answer_question", "verify_answer"]
    sent = provider.asked[0][1]
    assert sent["question"] == "Why Alpha?" and sent["report"]["preferred_vendor"] == "Alpha"
    assert not any(e.get("type") == "intake" for e in events)  # the session is unchanged


def test_a_rejected_answer_is_redrafted_once_with_the_reason_then_given_up_safely():
    report = make_report()
    bad = SynthesisCheck(reason="Adds a price.", faithful=False)
    provider = Provider(proposals=[answer(), answer(text="Alpha is cheap.")], checks=[bad, bad])
    text, _ = ask(provider, report, session(report))
    assert text == UNVERIFIED
    second = provider.asked[2][1]
    assert "Adds a price" in str(second["feedback"])
    fixed = Provider(proposals=[answer(text="Wrong."), answer()], checks=[bad, faithful()])
    assert ask(fixed, report, session(report))[0] == "Alpha can be self-hosted. [1]"


def test_what_the_report_does_not_cover_is_said_plainly_with_the_way_forward():
    report = make_report()
    proposal = answer("not_covered", "The report has no SOC 2 findings.", (), ("SOC 2 status",))
    text, _ = ask(Provider(proposals=[proposal]), report, session(report))
    assert "no SOC 2 findings" in text and "Not in this report: SOC 2 status." in text
    assert "revised comparison" in text


def test_a_concept_question_needs_no_citation_and_no_model_check():
    report = make_report()
    provider = Provider(proposals=[answer("about_concepts", "Unknown means no evidence.", ())])
    text, _ = ask(provider, report, session(report), "What does unknown mean?")
    assert text == "Unknown means no evidence."
    assert [task for task, _ in provider.asked] == ["answer_question"]


def test_without_the_report_the_assistant_says_so_instead_of_guessing():
    report = make_report()
    provider = Provider()
    text, _ = ask(provider, None, session(report))
    assert text == NO_REPORT and provider.asked == []


def test_a_correction_still_revises_the_brief_and_a_confirmation_still_accepts():
    report = make_report()
    revised = UnderstandingDecision(intent="respond", brief=brief(), reply="Updated.")
    text, events = ask(
        Provider(decision=revised), report, session(report), "Must support self-hosting"
    )
    assert "Updated." in text
    assert any(
        e.get("type") == "intake" and e["state"]["phase"] == "awaiting_confirmation" for e in events
    )
    confirm = UnderstandingDecision(intent="confirm", brief=None, reply="")
    text, events = ask(Provider(decision=confirm), report, session(report), "yes accept it")
    assert "accepted" in text


# --- a guest asking about the report through the API ----------------------------------------


def stream(client, **body):
    import json

    response = client.post("/api/v1/chat/stream", json={"request_id": str(uuid4()), **body})
    assert response.status_code == 200, response.text
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


def reply_of(events):
    return "".join(e.get("text", "") for e in events if e.get("type") == "delta")


def test_a_guest_can_ask_about_the_report_only_with_the_report_the_state_names():
    from chat_fakes import SyntheticResearchModel, SyntheticSources, summary
    from fastapi.testclient import TestClient

    from vendor_intelligence.api.chat import get_provider, get_sources
    from vendor_intelligence.api.main import app

    class GuestProvider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {}
            if state.phase == "awaiting_confirmation":
                return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}
            return UnderstandingDecision(intent="respond", brief=None, reply=""), {}

    app.dependency_overrides[get_provider] = lambda: GuestProvider()
    app.dependency_overrides[get_sources] = lambda: SyntheticSources()
    try:
        client = TestClient(app)
        first = stream(client, message="Observability with a $200 budget")
        history = [
            {"role": "user", "content": "Observability with a $200 budget"},
            {"role": "assistant", "content": reply_of(first)},
        ]
        second = stream(
            client, message="Looks right, go", history=history, state_token=first[-1]["state_token"]
        )
        report = second[-1]["report"]
        assert report is not None and second[-1]["intake"]["report_hash"]
        assert len(second[-1]["intake"]["runs"]) == 1
        history += [
            {"role": "user", "content": "Looks right, go"},
            {"role": "assistant", "content": reply_of(second)},
        ]
        token = second[-1]["state_token"]
        asked = stream(
            client,
            message="Why that first finding?",
            history=history,
            state_token=token,
            report=report,
        )
        text = reply_of(asked)
        assert text.startswith("v1: ") and text.rstrip().endswith("]")
        assert asked[-1]["intake"]["phase"] == "report_review"
        tampered = {**report, "limitations": ["edited by the browser"]}
        blocked = stream(
            client,
            message="Why that first finding?",
            history=history,
            state_token=token,
            report=tampered,
        )
        assert reply_of(blocked) == NO_REPORT
        missing = stream(
            client, message="Why that first finding?", history=history, state_token=token
        )
        assert reply_of(missing) == NO_REPORT
    finally:
        app.dependency_overrides.pop(get_provider, None)
        app.dependency_overrides.pop(get_sources, None)


def test_gaps_are_listed_without_doubled_periods_and_the_hint_only_follows_not_covered():
    report = make_report()
    partly = answer(gaps=("Pricing for self-hosting.",))
    text, _ = ask(Provider(proposals=[partly], checks=[faithful()]), report, session(report))
    assert text.endswith("Not in this report: Pricing for self-hosting.")
    assert "revised comparison" not in text
