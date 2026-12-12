"""A run that stops to ask the person, and carries on from their answer (real Postgres)."""

import dataclasses
import json
from uuid import uuid4

import pytest
import test_persistence
from chat_fakes import SyntheticResearchModel, SyntheticSources, summary
from sqlalchemy import select
from sqlalchemy.orm import Session

from vendor_intelligence.api.chat import get_provider, get_sources
from vendor_intelligence.api.main import app
from vendor_intelligence.domain.intake import UnderstandingDecision

pytestmark = pytest.mark.postgres

BRIEF = "Observability for our agents with a $200 budget"


@pytest.fixture(name="database")
def chat_database():
    yield from test_persistence.database.__wrapped__()


@pytest.fixture(name="clients")
def chat_clients(database, monkeypatch):
    yield from test_persistence.clients.__wrapped__(database, monkeypatch)


@pytest.fixture(autouse=True)
def database_in_use(database, monkeypatch, human_questions):
    monkeypatch.setattr("vendor_intelligence.api.chat.get_engine", lambda: database)
    app.dependency_overrides[sources_key] = lambda: SyntheticSources()
    yield
    app.dependency_overrides.pop(get_provider, None)
    app.dependency_overrides.pop(sources_key, None)


sources_key = get_sources


def events(response):
    assert response.status_code == 200, response.text
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


class Model(SyntheticResearchModel):
    """The synthetic model, recording what its researchers were asked to do."""

    model = "synthetic-model"

    def __init__(self, asks=False, retry=False):
        self.asks = asks
        self.retry = retry
        self.tasks: list[str] = []

    async def understand(self, messages, state):
        if state is None:
            return summary(messages), {}
        if state.phase == "awaiting_confirmation":
            return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}
        return UnderstandingDecision(intent="respond", brief=None, reply=""), {}

    async def agent_step(self, system, messages, tools):
        task = messages[0]["content"]
        if task.startswith("STEP 0\n"):  # a researcher's first step in a pass
            self.tasks.append(task)
        if (
            self.asks
            and "ask_user" in {item["function"]["name"] for item in tools}
            and "vendor_id v1" in task
            and "ask_user" not in task
            and "The buyer said" not in task
            and len(messages) > 1
        ):
            call = {
                "question": "Which edition do you mean?",
                "why": "Self-hosted and cloud are priced differently.",
                "kind": "scope",
                "options": ["Cloud", "Self-hosted"],
                "requirement_ids": ["r1"],
                "if_skipped": "I will treat the edition as unknown.",
            }
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"call_{uuid4().hex[:8]}",
                        "type": "function",
                        "function": {"name": "ask_user", "arguments": json.dumps(call)},
                    }
                ],
            }
            return message, {"input_tokens": 10, "output_tokens": 10}
        return await super().agent_step(system, messages, tools)

    async def generate(self, task, data, schema):
        if task == "review" and self.retry:
            from vendor_intelligence.domain.contracts import FollowUp, GapReview

            value = GapReview(
                decisions=[
                    FollowUp(
                        vendor_id=item["vendor_id"],
                        requirement_id=item["requirement_id"],
                        action="retry",
                        angle="Look at the security page",
                        reason="Synthetic: retry.",
                    )
                    for item in data["gaps"]
                ]
            )
            return value, {"input_tokens": 10, "output_tokens": 10}
        return await super().generate(task, data, schema)


def start(client, model):
    """A conversation whose brief is confirmed, so the next call is the one that researches."""
    app.dependency_overrides[get_provider] = lambda: model
    first = events(
        client.post("/api/v1/chat/stream", json={"request_id": str(uuid4()), "message": BRIEF})
    )
    return first[0]["conversation_id"]


def confirm(client, conversation):
    return events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )


def answer(client, conversation, answers, request_id=None):
    return client.post(
        f"/api/v1/chat/conversations/{conversation}/answer",
        json={"request_id": request_id or str(uuid4()), "answers": answers},
    )


def detail(client, conversation):
    return client.get(f"/api/v1/chat/conversations/{conversation}").json()


def test_a_run_pauses_on_the_candidates_it_chose_and_carries_on_from_the_answer(clients, database):
    client, other = clients
    model = Model()
    conversation = start(client, model)
    paused = confirm(client, conversation)

    # The run stops with a question instead of finishing, and says so.
    asked = next(item for item in paused if item["type"] == "question")["questions"]
    assert [item["id"] for item in asked] == ["plan", "usage"] and asked[0]["multiple"] is True
    assert asked[1]["kind"] == "cost" and asked[1]["options"] == []
    assert [item["label"] for item in asked[0]["options"]] == ["v1", "v2"]
    assert paused[-1]["type"] == "completed" and paused[-1]["awaiting_input"] is True
    assert paused[-1]["report"] is None and not model.tasks  # nothing was researched yet

    waiting = detail(client, conversation)
    assert [item["id"] for item in waiting["pending_questions"]] == ["plan", "usage"]
    assert waiting["resumable"] is False  # this is a question, not a crashed run
    assert waiting["messages"][-1]["role"] == "assistant"
    assert "I chose these candidates to compare" in waiting["messages"][-1]["content"]
    assert "What usage should I price?" in waiting["messages"][-1]["content"]
    assert waiting["intake"]["phase"] == "research_ready"

    # Answers must be for what was asked; nothing is run for a bad one.
    bad = answer(client, conversation, {"plan": {"selected": ["Unknown vendor"]}})
    assert bad.status_code == 422 and not model.tasks
    assert answer(client, conversation, {"nope": {"text": "x"}}).status_code == 422
    assert (
        client.post(
            f"/api/v1/chat/conversations/{conversation}/answer",
            headers=other,
            json={"request_id": str(uuid4()), "answers": {}},
        ).status_code
        == 404
    )

    request_id = str(uuid4())
    done = events(
        answer(
            client,
            conversation,
            {"plan": {"selected": ["v1", "v2"], "text": "Acme Cloud"}},
            request_id,
        )
    )
    assert done[-1]["type"] == "completed" and done[-1]["awaiting_input"] is False
    report = done[-1]["report"]
    assert [item["name"] for item in report["candidates"]] == ["v1", "v2", "Acme Cloud"]
    assert any("Buyer reviewed the candidates" in item for item in report["limitations"])
    # Each candidate was researched once: the answer continued the run, it did not restart it.
    assert len(model.tasks) == 3

    after = detail(client, conversation)
    assert after["pending_questions"] == [] and after["resumable"] is False
    roles = [item["role"] for item in after["messages"]]
    assert roles == ["user", "assistant", "user", "assistant", "user", "assistant"]
    assert after["messages"][-2]["content"] == "Candidates: v1; v2; Acme Cloud\nUsage: skipped"
    assert after["intake"]["phase"] == "report_review"
    assert len(after["intake"]["runs"]) == 1

    # The same request again returns the same answer instead of running again.
    again = events(answer(client, conversation, {"plan": {"skipped": True}}, request_id))
    assert again[-1]["report"] == done[-1]["report"] and len(model.tasks) == 3
    # And with nothing waiting, a new request is refused.
    refused = answer(client, conversation, {"plan": {"skipped": True}})
    assert refused.status_code == 409 and refused.json()["detail"]["code"] == "nothing_to_answer"

    from vendor_intelligence.storage.chat_models import ChatRun

    with Session(database) as session:
        runs = session.scalars(select(ChatRun).order_by(ChatRun.created_at)).all()
        assert [item.status for item in runs] == ["completed"] * 3
        assert runs[-1].routing["task_type"] == "answer_questions"


def test_skipping_the_question_researches_the_candidates_as_planned(clients):
    client, _ = clients
    model = Model()
    conversation = start(client, model)
    confirm(client, conversation)
    done = events(answer(client, conversation, {"plan": {"skipped": True}}))
    assert [item["name"] for item in done[-1]["report"]["candidates"]] == ["v1", "v2"]
    assert len(model.tasks) == 2
    assert (
        detail(client, conversation)["messages"][-2]["content"]
        == "Candidates: skipped\nUsage: skipped"
    )


def test_the_buyer_must_keep_at_least_two_candidates(clients):
    client, _ = clients
    model = Model()
    conversation = start(client, model)
    confirm(client, conversation)
    # One candidate is too few: the run asks again instead of failing.
    again = events(answer(client, conversation, {"plan": {"selected": ["v1"]}}))
    asked = next(item for item in again if item["type"] == "question")["questions"]
    assert asked[0]["question"] == "Please keep at least two candidates to compare."
    assert not model.tasks
    done = events(answer(client, conversation, {"plan": {"selected": ["v1"], "text": "Beta"}}))
    assert [item["name"] for item in done[-1]["report"]["candidates"]] == ["v1", "Beta"]
    roles = [item["role"] for item in detail(client, conversation)["messages"]]
    assert roles == [
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
        "assistant",
        "user",
        "assistant",
    ]


def test_a_researcher_can_ask_mid_job_and_only_that_candidate_looks_again(clients):
    client, _ = clients
    model = Model(asks=True)
    conversation = start(client, model)
    confirm(client, conversation)
    paused = events(answer(client, conversation, {"plan": {"skipped": True}}))
    asked = next(item for item in paused if item["type"] == "question")["questions"]
    assert len(asked) == 1 and asked[0]["kind"] == "scope"
    assert asked[0]["question"] == "Which edition do you mean?"
    assert [item["label"] for item in asked[0]["options"]] == ["Cloud", "Self-hosted"]
    assert asked[0]["skip_effect"] == "I will treat the edition as unknown."
    assert asked[0]["candidate_id"] == "v1" and paused[-1]["report"] is None
    first_round = len(model.tasks)
    assert first_round == 2  # both candidates did their first pass before the pause

    waiting = detail(client, conversation)
    assert [item["id"] for item in waiting["pending_questions"]] == [asked[0]["id"]]
    done = events(answer(client, conversation, {asked[0]["id"]: {"selected": ["Self-hosted"]}}))
    assert done[-1]["type"] == "completed" and done[-1]["report"] is not None
    # Only v1 was researched again, with the buyer's answer as context and as its focus.
    extra = model.tasks[first_round:]
    assert len(extra) == 1 and "vendor_id v1" in extra[0]
    assert "The buyer said (asked: Which edition do you mean?): Self-hosted" in extra[0]
    assert "Unresolved focus" in extra[0]
    report = done[-1]["report"]
    assert any("Self-hosted" in item for item in report["context"])
    # The answer is context for the research. It is not a finding and not evidence.
    assert all("Self-hosted" not in item["claim"] for item in report["findings"])
    assert all("Self-hosted" not in item["supporting_excerpt"] for item in report["evidence"])
    messages = detail(client, conversation)["messages"]
    assert messages[-2]["content"] == "Scope: Self-hosted"


def test_a_skipped_question_is_noted_and_nothing_is_researched_again(clients):
    client, _ = clients
    model = Model(asks=True)
    conversation = start(client, model)
    confirm(client, conversation)
    paused = events(answer(client, conversation, {"plan": {"skipped": True}}))
    asked = next(item for item in paused if item["type"] == "question")["questions"]
    done = events(answer(client, conversation, {asked[0]["id"]: {"skipped": True}}))
    assert len(model.tasks) == 2
    assert any(
        "The buyer skipped a question (Which edition do you mean?)" in item
        for item in done[-1]["report"]["limitations"]
    )


def test_a_spend_gate_before_a_follow_up_round_can_be_declined_or_accepted(clients, monkeypatch):
    from vendor_intelligence.agents import ask as ask_module

    # The synthetic model has no price, so use a threshold that is always reached.
    monkeypatch.setattr(
        ask_module, "LIMITS", dataclasses.replace(ask_module.LIMITS, follow_up_approval_usd=0.0)
    )
    client, _ = clients

    def run(choice):
        model = Model(retry=True)
        conversation = start(client, model)
        confirm(client, conversation)
        gate = events(answer(client, conversation, {"plan": {"skipped": True}}))
        asked = next(item for item in gate if item["type"] == "question")["questions"]
        assert asked[0]["kind"] == "follow_up" and asked[0]["header"] == "More research"
        assert [item["label"] for item in asked[0]["options"]] == [
            "Research further",
            "Accept as unknown",
        ]
        assert "spent $0.00" in asked[0]["why"]
        first_round = len(model.tasks)
        done = events(answer(client, conversation, {asked[0]["id"]: {"selected": [choice]}}))
        return done[-1]["report"], len(model.tasks) - first_round

    declined, extra = run("Accept as unknown")
    assert extra == 0 and declined["follow_up_rounds"] == 0
    assert any("chose not to research further" in item for item in declined["limitations"])
    accepted, extra = run("Research further")
    assert extra >= 1


def test_a_guest_is_never_stopped_to_be_asked(database):
    from fastapi.testclient import TestClient

    app.dependency_overrides[get_provider] = lambda: Model(asks=True)
    guest = TestClient(app)
    first = events(
        guest.post("/api/v1/chat/stream", json={"request_id": str(uuid4()), "message": BRIEF})
    )
    token = first[-1]["state_token"]
    history = [
        {"role": "user", "content": BRIEF},
        {"role": "assistant", "content": "".join(i.get("text", "") for i in first)},
    ]
    done = events(
        guest.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "message": "That captures my needs; take the next step",
                "history": history,
                "state_token": token,
            },
        )
    )
    assert not any(item["type"] == "question" for item in done)
    assert done[-1]["type"] == "completed" and done[-1]["report"] is not None


def test_after_a_restart_the_asked_candidate_is_researched_again_not_replaced_by_a_fragment(
    clients,
):
    from vendor_intelligence.graph import paused

    client, _ = clients
    model = Model(asks=True)
    conversation = start(client, model)
    confirm(client, conversation)
    gate = events(answer(client, conversation, {"plan": {"skipped": True}}))
    asked = next(item for item in gate if item["type"] == "question")["questions"]
    first_round = len(model.tasks)
    paused._held.clear()  # the process that held the working notes is gone
    done = events(answer(client, conversation, {asked[0]["id"]: {"selected": ["Cloud"]}}))
    extra = model.tasks[first_round:]
    assert len(extra) == 1 and "vendor_id v1" in extra[0]
    # Nothing to focus on, so the candidate starts over with the answer as buyer context.
    assert "Unresolved focus" not in extra[0] and "The buyer said" in extra[0]
    report = done[-1]["report"]
    assert {item["vendor_id"] for item in report["findings"]} == {"v1", "v2"}
    assert [item["requirement_id"] for item in report["findings"] if item["vendor_id"] == "v1"]


def test_the_buyer_is_asked_for_usage_and_the_answer_prices_every_plan(clients):
    from vendor_intelligence.domain.pricing import Factor, Quantity, UsageScenario

    class Priced(Model):
        def plans_for(self, vendor_id, requirements):
            return [
                {
                    "name": "Pro",
                    "base_price_usd": 25,
                    "included_units": 1000,
                    "driver": "users",
                    "overage_usd": 2,
                    "overage_per_units": 1000,
                    "passage_ids": ["p1:0"],
                }
            ]

        async def generate(self, task, data, schema):
            if task == "extract_usage":
                said = " ".join(data["buyer_context"])
                found = [
                    Quantity(
                        name="users",
                        description="Users",
                        factors=[Factor(value=2000, per="none", quote="2000 users")],
                    )
                ] * ("2000 users" in said)
                value = UsageScenario(
                    quantities=found,
                    seats=None,
                    budget_cap_usd_per_month=None,
                    budget_requirement_id=None,
                )
                return value, {}
            return await super().generate(task, data, schema)

    client, _ = clients
    model = Priced()
    conversation = start(client, model)
    paused = confirm(client, conversation)
    asked = next(item for item in paused if item["type"] == "question")["questions"]
    usage = next(item for item in asked if item["id"] == "usage")
    assert "What usage should I price?" in usage["question"] and usage["options"] == []
    done = events(
        answer(
            client,
            conversation,
            {"plan": {"skipped": True}, "usage": {"text": "about 2000 users"}},
        )
    )
    report = done[-1]["report"]
    # 2,000 users: 1,000 included, 1,000 over at $2 per 1,000, on top of $25 a month.
    assert {item["monthly_usd"] for item in report["cost_estimates"]} == {27.0}
    cost = [item for item in report["findings"] if item["requirement_id"] == "cost"]
    assert len(cost) == 2 and all("$27.00" in item["claim"] for item in cost)
    assert any("about 2000 users" in item for item in report["context"])
    messages = detail(client, conversation)["messages"]
    assert messages[-2]["content"] == "Candidates: skipped\nUsage: about 2000 users"
