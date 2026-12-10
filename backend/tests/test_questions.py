"""Questions a run asks mid-job: the contract, the rules for when to ask, and the ask_user tool."""

import pytest
from pydantic import ValidationError

from vendor_intelligence.agents.ask import (
    candidate_from_name,
    focus_for,
    lead_chose_candidates,
    names_in,
)
from vendor_intelligence.agents.researcher import ASK_TOOL, TOOLS, Workspace, queue_question
from vendor_intelligence.domain.contracts import Candidate, Finding, Requirement
from vendor_intelligence.domain.intake import Brief, BriefItem, IntakeState
from vendor_intelligence.domain.questions import (
    Answer,
    Option,
    Question,
    answer_message,
    check_answers,
    describe,
    normalise,
    parse_answers,
    question_message,
)
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.limits import LIMITS


def question(**changes):
    base = {
        "id": "q1",
        "kind": "scope",
        "header": "Edition",
        "question": "Which edition do you mean?",
        "options": [Option(label="Cloud"), Option(label="Self-hosted")],
    }
    return Question(**{**base, **changes})


def test_an_answer_must_fit_the_question_it_answers():
    asked = [question(), question(id="q2", multiple=True)]
    check_answers(asked, {"q1": Answer(selected=["Cloud"]), "q2": Answer(selected=["Cloud"])})
    for bad in (
        {"nope": Answer(selected=["Cloud"])},  # a question that was not asked
        {"q1": Answer(selected=["Enterprise"])},  # an option that was not offered
        {"q1": Answer(selected=["Cloud", "Self-hosted"])},  # two for a single-choice question
        {"q2": Answer(selected=["Cloud", "Cloud"])},  # the same option twice
    ):
        with pytest.raises(ValueError):
            check_answers(asked, bad)
    check_answers(asked, {"q1": Answer(text="Our own words")})  # free text is always allowed


def test_answers_read_back_as_the_persons_own_message():
    asked = [question(), question(id="q2", header="Usage", options=[])]
    answers = {"q1": Answer(selected=["Cloud"], text="EU region"), "q2": Answer(skipped=True)}
    assert describe(answers["q1"]) == "Cloud; EU region"
    assert describe(Answer()) == "skipped"  # nothing chosen and nothing typed is a skip
    assert answer_message(asked, answers) == "Edition: Cloud; EU region\nUsage: skipped"
    assert answer_message(asked, {}) == "Edition: skipped\nUsage: skipped"
    assert question_message(asked[:1]) == "Before I continue: Which edition do you mean?"
    assert question_message(asked).startswith("Before I continue, I need your input:")


def test_the_resume_value_is_parsed_strictly():
    parsed = parse_answers(
        {"answers": {"q1": {"selected": ["Cloud"], "text": "", "skipped": False}}}
    )
    assert parsed["q1"].selected == ["Cloud"]
    assert parse_answers(None) == {}
    with pytest.raises(ValidationError):
        parse_answers({"answers": {"q1": {"selected": "Cloud", "extra": 1}}})
    with pytest.raises(ValidationError):
        Answer(text="x" * 501)


def test_the_same_question_in_other_words_of_case_is_the_same_question():
    assert normalise("Which  edition do you mean?") == normalise("which edition do you MEAN")


def brief(*texts):
    return IntakeState(
        brief_id="00000000-0000-0000-0000-000000000001",
        phase="research_ready",
        brief=Brief(
            items=[
                BriefItem(
                    topic=f"Topic {i}",
                    understanding=text,
                    kind="constraint",
                    source_index=0,
                    source_quote=text[:40],
                )
                for i, text in enumerate(texts)
            ]
        ),
    )


def test_the_buyer_is_asked_only_about_candidates_they_did_not_name():
    langsmith = Candidate(id="ls", name="LangSmith", vendor="LangChain", query="x")
    helicone = Candidate(id="he", name="Helicone", vendor="Helicone", query="x")
    named = brief("Compare LangSmith and Helicone for tracing")
    assert not lead_chose_candidates([langsmith, helicone], named)
    # The vendor counts as naming the product, in any case.
    assert not lead_chose_candidates([langsmith], brief("we already use langchain"))
    assert lead_chose_candidates([langsmith, helicone], brief("We need agent tracing"))
    assert lead_chose_candidates([langsmith, helicone], brief("Compare LangSmith for tracing"))


def test_candidates_the_buyer_adds_get_unique_ids_and_a_vendor_to_verify():
    taken = {"acme-cloud"}
    added = candidate_from_name("Acme Cloud", taken)
    assert added.id == "acme-cloud-2" and added.name == "Acme Cloud"
    assert "Acme Cloud" in added.query
    assert candidate_from_name("!!!", set()).id == "candidate"
    assert names_in("Acme, Beta;\n Acme ,  ") == ["Acme", "Beta"]


def test_a_cost_answer_also_re_records_the_cost_requirement_but_never_asks_for_a_verdict_on_it():
    requirements = [
        Requirement(id="r1", text="SSO", kind="constraint"),
        Requirement(id="r2", text="Under $500 a month", kind="constraint"),
    ]
    findings = [
        Finding(
            requirement_id="r1",
            claim="Unclear",
            verdict="unknown",
            vendor_id="v1",
            evidence_ids=[],
            verification_status="not_checked",
            verifier_reason="",
            confidence="limited",
        )
    ]
    ask = question(kind="cost", candidate_id="v1", requirement_ids=["r2", "nope"])
    state = {"requirements": requirements, "findings": findings}
    focus = focus_for(ask, state, "2 million requests", "r2")
    # r2 is computed by code, so it is not chased as a finding; the unknown one is.
    assert set(focus) == {"r1", "r2"}
    assert "2 million requests" in focus["r1"] and "price plans" in focus["r2"]
    scope = question(candidate_id="v1", requirement_ids=["r1"])
    assert set(focus_for(scope, state, "Cloud", None)) == {"r1"}
    assert focus_for(question(candidate_id="other"), state, "Cloud", None) == {}


class Runtime:
    def __init__(self, can_ask):
        self.context = ResearchContext(model=None, can_ask=can_ask)  # type: ignore[arg-type]


def agent_state():
    candidate = Candidate(id="v1", name="V1", vendor="V1", query="x")
    return {"candidate": candidate, "workspace": Workspace()}


def test_ask_user_is_offered_only_when_the_buyer_can_be_asked():
    names = {item["function"]["name"] for item in TOOLS}
    assert "ask_user" not in names  # never part of the base tool set
    assert ASK_TOOL["function"]["name"] == "ask_user"
    result, note = queue_question({"question": "Which edition?"}, agent_state(), Runtime(False))
    assert "error" in result and note == "ask_user unavailable"


def test_the_agent_may_ask_a_few_distinct_questions_and_no_more():
    state, runtime = agent_state(), Runtime(True)
    args = {
        "question": "Which edition do you mean?",
        "why": "Pricing differs",
        "kind": "scope",
        "options": ["Cloud", "Self-hosted", "Cloud"],
        "requirement_ids": ["r1"],
        "if_skipped": "I will assume Cloud.",
    }
    result, _ = queue_question(args, state, runtime)
    asked = state["workspace"].questions
    assert result["ok"] and len(asked) == 1
    assert [item.label for item in asked[0].options] == ["Cloud", "Self-hosted"]  # no duplicates
    assert asked[0].candidate_id == "v1" and asked[0].skip_effect == "I will assume Cloud."
    assert asked[0].header == "Scope" and asked[0].requirement_ids == ["r1"]
    # The same question again is not asked twice.
    again, _ = queue_question({**args, "question": "which EDITION do you mean"}, state, runtime)
    assert again["ok"] and len(asked) == 1
    queue_question({"question": "Which region?", "kind": "weird"}, state, runtime)
    assert asked[1].kind == "scope"  # an unknown kind falls back to scope
    for number in range(2, LIMITS.max_questions_per_candidate):
        queue_question({"question": f"Another question {number}?"}, state, runtime)
    assert len(asked) == LIMITS.max_questions_per_candidate
    refused, note = queue_question({"question": "And which plan?"}, state, runtime)
    assert (
        "error" in refused and "limit" in note and len(asked) == LIMITS.max_questions_per_candidate
    )
    empty, _ = queue_question({"question": "  "}, agent_state(), runtime)
    assert "error" in empty
