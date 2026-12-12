import json
from uuid import uuid4

import pytest
import test_persistence
from chat_fakes import SyntheticResearchModel, SyntheticSources, summary
from chat_fakes import response as model_response
from sqlalchemy import event, func, inspect, select, text
from sqlalchemy.orm import Session

from vendor_intelligence.api.chat import get_provider, get_sources
from vendor_intelligence.api.main import app
from vendor_intelligence.domain.intake import UnderstandingDecision
from vendor_intelligence.storage.database import PersistenceUnavailable

pytestmark = pytest.mark.postgres


@pytest.fixture(name="database")
def chat_database():
    yield from test_persistence.database.__wrapped__()


@pytest.fixture(name="clients")
def chat_clients(database, monkeypatch):
    yield from test_persistence.clients.__wrapped__(database, monkeypatch)


@pytest.fixture(autouse=True)
def provider(database, monkeypatch):
    monkeypatch.setattr("vendor_intelligence.api.chat.get_engine", lambda: database)

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            return model_response("What deployment do you prefer?"), {
                "input_tokens": 10,
                "output_tokens": 6,
            }

    app.dependency_overrides[get_provider] = lambda: Provider()
    app.dependency_overrides[get_sources] = lambda: SyntheticSources()
    yield
    app.dependency_overrides.pop(get_provider, None)
    app.dependency_overrides.pop(get_sources, None)


def events(response):
    return [
        json.loads(line[6:]) for line in response.text.splitlines() if line.startswith("data: ")
    ]


def test_active_history_is_paginated_and_limits_are_validated(clients):
    client, _ = clients
    for index in range(3):
        assert (
            events(
                client.post(
                    "/api/v1/chat/stream",
                    json={
                        "request_id": str(uuid4()),
                        "message": f"Conversation {index}",
                    },
                )
            )[-1]["type"]
            == "completed"
        )
    first = client.get("/api/v1/chat/conversations?limit=1&offset=0").json()["items"]
    second = client.get("/api/v1/chat/conversations?limit=1&offset=1").json()["items"]
    assert len(first) == len(second) == 1
    assert first[0]["id"] != second[0]["id"]
    for query in ("limit=101", "offset=-1"):
        assert client.get(f"/api/v1/chat/conversations?{query}").status_code == 422


def test_current_history_fails_closed_when_database_is_unavailable(clients, monkeypatch):
    def unavailable():
        raise PersistenceUnavailable

    monkeypatch.setattr("vendor_intelligence.api.chat.get_engine", unavailable)
    response = clients[0].get("/api/v1/chat/conversations")
    assert response.status_code == 503
    assert response.json() == {"detail": "Persistence is unavailable"}


def test_review_state_survives_reload_and_replay_returns_its_original_version(clients, database):
    from vendor_intelligence.storage.chat_models import ChatRun, Conversation

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {"input_tokens": 20, "output_tokens": 30}
            return UnderstandingDecision(intent="confirm", brief=None, reply=""), {
                "input_tokens": 30,
                "output_tokens": 10,
            }

    app.dependency_overrides[get_provider] = lambda: Provider()
    client, other = clients
    first_request = {"request_id": str(uuid4()), "message": "Observability with a $200 budget"}
    first = events(client.post("/api/v1/chat/stream", json=first_request))
    conversation = first[0]["conversation_id"]
    original = first[-1]["intake"]
    assert original["phase"] == "awaiting_confirmation"
    loaded = client.get(f"/api/v1/chat/conversations/{conversation}").json()
    assert loaded["intake"] == original
    second = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )
    assert second[-1]["intake"]["phase"] == "report_review"
    report = second[-1]["report"]
    assert report["brief_id"] == original["brief_id"]
    assert len(report["findings"]) == 4  # each candidate: its requirement and the cost row
    assert report["review_status"] == "pending"
    assert any(item.get("message", "").startswith("Verifier:") for item in second)
    assert second[-1]["intake"]["brief_id"] == original["brief_id"]
    replay = events(client.post("/api/v1/chat/stream", json=first_request))
    assert replay[-1]["intake"] == original
    assert replay[-1]["report"] is None
    loaded = client.get(f"/api/v1/chat/conversations/{conversation}").json()
    assert loaded["report"] == report
    accepted = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "I accept this reviewed comparison",
            },
        )
    )
    assert accepted[-1]["intake"]["phase"] == "completed"
    assert accepted[-1]["intake"]["report_id"] == report["id"]
    assert (
        client.get(f"/api/v1/chat/conversations/{conversation}", headers=other).status_code == 404
    )
    with Session(database) as session:
        assert session.scalar(select(Conversation)).intake["phase"] == "completed"
        runs = session.scalars(select(ChatRun)).all()
        research_run = next(item for item in runs if item.report)
        # 19 routed calls (plan, usage extraction because the brief states a number, 2 x 6 agent
        # steps (the scripted agent also records the built-in cost row), 2 verify, the lead's review
        # of the one unresolved cell, synthesize, check), each recorded as started + completed.
        assert len(research_run.steps) == 38
        assert all(
            item["selected_provider"] == "synthetic"
            for item in research_run.steps
            if item["status"] == "started"
        )
        assert len(runs) == 3


def test_signed_in_chat_is_automatic_owned_and_idempotent(clients, database):
    from vendor_intelligence.storage.chat_models import ChatActivity, ChatRun, Conversation

    client, other = clients
    payload = {"request_id": str(uuid4()), "message": "Compare databases"}
    response = client.post("/api/v1/chat/stream", json=payload)
    assert response.status_code == 200, response.text
    result = events(response)
    conversation_id = result[0]["conversation_id"]
    assert conversation_id
    assert result[-1]["type"] == "completed"
    history = client.get("/api/v1/chat/conversations").json()["items"]
    assert history[0]["id"] == conversation_id
    detail = client.get(f"/api/v1/chat/conversations/{conversation_id}").json()
    assert [message["role"] for message in detail["messages"]] == ["user", "assistant"]
    replay = events(client.post("/api/v1/chat/stream", json=payload))
    assert replay[0]["run_id"] == result[0]["run_id"]
    assert replay[-1]["type"] == "completed"
    assert client.get("/api/v1/chat/conversations", headers=other).json()["items"] == []
    assert (
        client.get(f"/api/v1/chat/conversations/{conversation_id}", headers=other).status_code
        == 404
    )
    assert (
        client.post(
            "/api/v1/chat/stream",
            headers=other,
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation_id,
                "message": "Continue",
            },
        ).status_code
        == 404
    )
    payload["message"] = "Different content"
    assert client.post("/api/v1/chat/stream", json=payload).status_code == 409
    with Session(database) as session:
        assert session.scalar(select(func.count()).select_from(Conversation)) == 1
        runs = session.scalars(select(ChatRun)).all()
        assert len(runs) == 1
        assert runs[0].routing["selected_provider"] == "synthetic"
        assert runs[0].usage["output_tokens"] == 6
        assert session.scalar(select(func.count()).select_from(ChatActivity)) == 2


def test_audit_failure_rolls_back_before_calling_the_provider(clients, database):
    from vendor_intelligence.storage.chat_models import ChatActivity, ChatRun, Conversation

    def break_audit(mapper, connection, target):
        target.event_type = "invalid"

    event.listen(ChatActivity, "before_insert", break_audit)
    try:
        response = clients[0].post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "message": "Must roll back",
            },
        )
        assert response.status_code == 503
    finally:
        event.remove(ChatActivity, "before_insert", break_audit)
    with Session(database) as session:
        for model in (Conversation, ChatRun, ChatActivity):
            assert session.scalar(select(func.count()).select_from(model)) == 0


def test_followup_uses_server_history_and_route_is_committed_before_call(clients, database):
    from test_persistence import OWNER

    from vendor_intelligence.storage.chat_models import ChatRun

    seen = []

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            with Session(database) as session:
                running = session.scalar(select(ChatRun).where(ChatRun.status == "running"))
                assert running.owner_id == OWNER
                assert running.routing["selected_model"] == self.model
            seen.append([item.content for item in messages])
            return model_response("What scale do you expect?"), {}

    app.dependency_overrides[get_provider] = lambda: Provider()
    client = clients[0]
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "message": "Compare databases",
            },
        )
    )[0]
    followup = {
        "request_id": str(uuid4()),
        "conversation_id": first["conversation_id"],
        "message": "Ten million vectors",
    }
    assert events(client.post("/api/v1/chat/stream", json=followup))[-1]["type"] == "completed"
    assert seen[1] == ["Compare databases", "What scale do you expect?", "Ten million vectors"]
    followup.update(
        request_id=str(uuid4()),
        history=[
            {"role": "user", "content": "fake"},
            {"role": "assistant", "content": "fake"},
        ],
    )
    assert client.post("/api/v1/chat/stream", json=followup).status_code == 422
    assert len(seen) == 2


def test_cancellation_closes_provider_and_records_cancelled_run(database):
    import asyncio

    from test_persistence import OWNER

    from vendor_intelligence.api.chat import chat
    from vendor_intelligence.domain.chat_contracts import ChatRequest
    from vendor_intelligence.storage.chat_models import ChatActivity, ChatRun

    closed = []

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            try:
                await asyncio.sleep(60)
            finally:
                closed.append(True)

    async def exercise():
        response = await chat(
            ChatRequest(request_id=uuid4(), message="Help"), Provider(), OWNER, SyntheticSources()
        )
        iterator = response.body_iterator
        assert '"type": "started"' in await anext(iterator)
        assert '"type": "stage"' in await anext(iterator)
        task = asyncio.create_task(anext(iterator))
        await asyncio.sleep(0.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task
        await iterator.aclose()

    asyncio.run(exercise())
    assert closed == [True]
    with Session(database) as session:
        run = session.scalar(select(ChatRun))
        assert run.status == "cancelled"
        assert run.reply is None
        assert session.scalars(select(ChatActivity.event_type)).all() == [
            "run.started",
            "run.cancelled",
        ]


def test_chat_tables_have_no_browser_grants_and_migration_is_additive(database):
    from test_persistence import migrate

    tables = {"chat_conversations", "chat_runs", "chat_activity"}
    with database.connect() as connection:
        assert (
            connection.execute(
                text("""
            SELECT count(*) FROM pg_class c JOIN pg_namespace n ON n.oid = c.relnamespace
            WHERE n.nspname = current_schema() AND c.relrowsecurity
            AND c.relname IN ('chat_conversations','chat_runs','chat_activity')
        """)
            ).scalar()
            == 3
        )
        assert (
            connection.execute(
                text("""
            SELECT count(*) FROM information_schema.table_privileges
            WHERE table_schema = current_schema()
            AND table_name IN ('chat_conversations','chat_runs','chat_activity')
            AND grantee IN ('PUBLIC','anon','authenticated')
        """)
            ).scalar()
            == 0
        )
    from langgraph.checkpoint.postgres import PostgresSaver

    saved = {name for name in inspect(database).get_table_names() if name.startswith("checkpoint")}
    assert saved >= {
        "checkpoints",
        "checkpoint_blobs",
        "checkpoint_writes",
        "checkpoint_migrations",
    }
    with database.connect() as connection:
        # Every graph checkpoint table, including any a later library version adds, is closed
        # to browser roles exactly like the chat tables.
        for table in saved:
            assert connection.execute(
                text(
                    "SELECT c.relrowsecurity FROM pg_class c JOIN pg_namespace n "
                    "ON n.oid = c.relnamespace WHERE n.nspname = current_schema() "
                    "AND c.relname = :name"
                ),
                {"name": table},
            ).scalar(), table
            assert (
                connection.execute(
                    text(
                        "SELECT count(*) FROM information_schema.table_privileges "
                        "WHERE table_schema = current_schema() AND table_name = :name "
                        "AND grantee IN ('PUBLIC','anon','authenticated')"
                    ),
                    {"name": table},
                ).scalar()
                == 0
            ), table
    with database.connect() as connection:
        # A library upgrade that adds a migration must be applied by a new Alembic migration.
        applied = connection.execute(text("SELECT max(v) FROM checkpoint_migrations")).scalar()
        assert applied == len(PostgresSaver.MIGRATIONS) - 1
    migrate(database, "0001", downgrade=True)
    assert not tables & set(inspect(database).get_table_names())
    assert not {n for n in inspect(database).get_table_names() if n.startswith("checkpoint")}
    assert "projects" in inspect(database).get_table_names()
    migrate(database)
    assert tables <= set(inspect(database).get_table_names())


def test_active_run_is_enforced_and_turns_are_uncapped(clients, database):
    from test_persistence import OWNER

    from vendor_intelligence.domain.chat_contracts import ChatRequest
    from vendor_intelligence.storage.chat_models import ChatRun
    from vendor_intelligence.storage.chat_store import ChatStore

    store = ChatStore(database)
    first = store.prepare(OWNER, ChatRequest(request_id=uuid4(), message="First"), {})
    payload = {
        "request_id": str(uuid4()),
        "conversation_id": str(first.conversation_id),
        "message": "Next",
    }
    assert clients[0].post("/api/v1/chat/stream", json=payload).status_code == 409
    store.finish(OWNER, first.run_id, "completed", "What scale?", {}, 1, None)
    for _ in range(19):
        turn = store.prepare(
            OWNER,
            ChatRequest(
                request_id=uuid4(), conversation_id=first.conversation_id, message="Continue"
            ),
            {},
        )
        store.finish(OWNER, turn.run_id, "completed", "What budget?", {}, 1, None)
    # There is no turn cap: a twenty-first turn is accepted.
    assert clients[0].post("/api/v1/chat/stream", json=payload).status_code == 200
    with Session(database) as session:
        assert session.scalar(select(func.count()).select_from(ChatRun)) == 21


def test_existing_ten_turn_conversation_can_finish_with_an_owned_recap(clients, database):
    from test_persistence import OWNER

    from vendor_intelligence.domain.chat_contracts import ChatRequest
    from vendor_intelligence.storage.chat_models import ChatRun
    from vendor_intelligence.storage.chat_store import ChatStore

    store = ChatStore(database)
    conversation_id = None
    for _ in range(10):
        turn = store.prepare(
            OWNER,
            ChatRequest(
                request_id=uuid4(),
                conversation_id=conversation_id,
                message="Deployment is not sure",
            ),
            {},
        )
        conversation_id = turn.conversation_id
        store.finish(OWNER, turn.run_id, "completed", "What budget?", {}, 1, None)

    class Summarizer:
        model = "synthetic-model"
        provider_name = "synthetic"

        async def understand(self, messages, state):
            return summary(messages), {"input_tokens": 12, "output_tokens": 15}

    app.dependency_overrides[get_provider] = lambda: Summarizer()
    result_response = clients[0].post(
        "/api/v1/chat/stream",
        json={
            "request_id": str(uuid4()),
            "conversation_id": str(conversation_id),
            "message": "A five-minute alert delay is acceptable",
        },
    )
    assert result_response.status_code == 200
    result = events(result_response)
    assert result[-1]["type"] == "completed"
    assert "A five-minute alert delay is acceptable" in "".join(
        item.get("text", "") for item in result
    )
    with Session(database) as session:
        run = session.scalar(
            select(ChatRun).where(ChatRun.user_input == "A five-minute alert delay is acceptable")
        )
        assert run.status == "completed"
        assert run.routing["selected_provider"] == "synthetic"
        assert run.routing["selected_model"] == "synthetic-model"
        assert run.usage["output_tokens"] == 15
        assert run.response_state["phase"] == "awaiting_confirmation"


def test_a_signed_in_followup_is_answered_from_the_report_stored_with_the_conversation(
    clients, database
):
    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {"input_tokens": 20, "output_tokens": 30}
            if state.phase == "awaiting_confirmation":
                return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}
            return UnderstandingDecision(intent="respond", brief=None, reply=""), {}

    app.dependency_overrides[get_provider] = lambda: Provider()
    client, _ = clients
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={"request_id": str(uuid4()), "message": "Observability with a $200 budget"},
        )
    )
    conversation = first[0]["conversation_id"]
    second = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )
    assert second[-1]["report"] is not None and len(second[-1]["intake"]["runs"]) == 1
    asked = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "Why that first finding?",
            },
        )
    )
    text = "".join(item.get("text", "") for item in asked if item["type"] == "delta")
    assert text.startswith("v1: ") and text.rstrip().endswith("]")
    assert asked[-1]["intake"]["phase"] == "report_review"
    assert asked[-1]["report"] is None  # an answer is not a new report
    assert len(asked[-1]["intake"]["runs"]) == 1


def test_signed_in_steps_are_saved_under_the_conversation_thread_and_read_back(clients, database):
    import asyncio

    from vendor_intelligence.agents.chat import build_chat_graph
    from vendor_intelligence.storage.checkpoints import open_checkpointer, thread_config

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {}
            return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}

    app.dependency_overrides[get_provider] = lambda: Provider()
    client, other = clients
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={"request_id": str(uuid4()), "message": "Observability with a $200 budget"},
        )
    )
    conversation = first[0]["conversation_id"]
    events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )
    with database.connect() as connection:
        threads = {
            row[0] for row in connection.execute(text("SELECT DISTINCT thread_id FROM checkpoints"))
        }
        namespaces = {
            row[0]
            for row in connection.execute(text("SELECT DISTINCT checkpoint_ns FROM checkpoints"))
        }
    assert threads == {conversation}  # one thread per conversation, nothing else
    assert any(ns.startswith("research:") for ns in namespaces)  # the research run is inside it

    async def read_back():
        async with open_checkpointer(database) as saver:
            graph = build_chat_graph(saver)
            return await graph.aget_state(thread_config(conversation))

    snapshot = asyncio.run(read_back())
    assert snapshot.next == () and snapshot.values["intake"].phase == "report_review"
    assert str(snapshot.values["report"].id) == str(snapshot.values["intake"].report_id)
    # Someone else's conversation id never reaches the checkpointer: it is refused first.
    refused = client.post(
        "/api/v1/chat/stream",
        headers=other,
        json={"request_id": str(uuid4()), "conversation_id": conversation, "message": "hi"},
    )
    assert refused.status_code == 404
    with database.connect() as connection:
        assert (
            connection.execute(text("SELECT count(DISTINCT thread_id) FROM checkpoints")).scalar()
            == 1
        )


def test_a_turn_stopped_before_research_is_resumed_from_its_saved_step(clients, database):
    import httpx
    from groq import RateLimitError

    from vendor_intelligence.storage.chat_models import ChatRun

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"
        quota_once = True

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {}
            if state.phase == "awaiting_confirmation":
                return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}
            return UnderstandingDecision(intent="respond", brief=None, reply=""), {}

        async def generate(self, task, data, schema):
            if task == "plan" and Provider.quota_once:
                Provider.quota_once = False
                raise RateLimitError(
                    "private provider body",
                    body=None,
                    response=httpx.Response(
                        429, request=httpx.Request("POST", "https://api.groq.com")
                    ),
                )
            return await super().generate(task, data, schema)

    app.dependency_overrides[get_provider] = lambda: Provider()
    client, _ = clients
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={"request_id": str(uuid4()), "message": "Observability with a $200 budget"},
        )
    )
    conversation = first[0]["conversation_id"]
    stopped = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )
    assert stopped[-1]["type"] == "error" and stopped[-1]["code"] == "quota_exceeded"
    detail = client.get(f"/api/v1/chat/conversations/{conversation}").json()
    assert detail["last_run_status"] == "failed" and detail["awaiting_reply"] is True
    assert detail["resumable"] is True  # the thread stopped with steps left to run

    request_id = str(uuid4())
    url = f"/api/v1/chat/conversations/{conversation}/resume"
    resumed = events(client.post(url, json={"request_id": request_id}))
    assert resumed[-1]["type"] == "completed"
    assert resumed[-1]["intake"]["phase"] == "report_review" and resumed[-1]["report"] is not None
    after = client.get(f"/api/v1/chat/conversations/{conversation}").json()
    assert after["resumable"] is False and after["messages"][-1]["role"] == "assistant"
    assert after["report"]["id"] == resumed[-1]["report"]["id"]
    assert len(after["intake"]["runs"]) == 1

    # The same request id again returns the same answer instead of running again.
    again = events(client.post(url, json={"request_id": request_id}))

    def text(items):
        return "".join(i.get("text", "") for i in items if i["type"] == "delta")

    assert text(again) == text(resumed) and again[-1]["report"] == resumed[-1]["report"]

    with Session(database) as session:
        runs = session.scalars(select(ChatRun).order_by(ChatRun.created_at)).all()
        failed = next(item for item in runs if item.status == "failed")
        resume_run = next(item for item in runs if item.routing.get("resume_of"))
        assert resume_run.routing["resume_of"] == str(failed.id)
        assert resume_run.status == "completed" and resume_run.user_input == "(resume)"


def test_resume_refuses_when_nothing_is_interrupted_or_the_caller_does_not_own_it(
    clients, database
):
    from fastapi.testclient import TestClient

    client, other = clients
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={"request_id": str(uuid4()), "message": "Compare databases"},
        )
    )
    conversation = first[0]["conversation_id"]
    url = f"/api/v1/chat/conversations/{conversation}/resume"
    answered = client.post(url, json={"request_id": str(uuid4())})
    assert answered.status_code == 409 and answered.json()["detail"]["code"] == "nothing_to_resume"
    assert client.get(f"/api/v1/chat/conversations/{conversation}").json()["resumable"] is False
    foreign = client.post(url, headers=other, json={"request_id": str(uuid4())})
    assert foreign.status_code == 404  # not found, and nothing said about its saved state
    missing = f"/api/v1/chat/conversations/{uuid4()}/resume"
    assert client.post(missing, json={"request_id": str(uuid4())}).status_code == 404
    guest = TestClient(app).post(url, json={"request_id": str(uuid4())})
    assert guest.status_code == 401


def test_a_runs_cost_is_stored_and_matches_the_cost_of_its_calls(clients, database, monkeypatch):
    from vendor_intelligence.storage.chat_models import ChatRun

    monkeypatch.setenv("MODEL_PRICES_JSON", '{"synthetic-model": {"input": 1.0, "output": 2.0}}')

    class Provider(SyntheticResearchModel):
        model = "synthetic-model"

        async def understand(self, messages, state):
            if state is None:
                return summary(messages), {"input_tokens": 20, "output_tokens": 30}
            return UnderstandingDecision(intent="confirm", brief=None, reply=""), {
                "input_tokens": 30,
                "output_tokens": 10,
            }

    app.dependency_overrides[get_provider] = lambda: Provider()
    client, _ = clients
    first = events(
        client.post(
            "/api/v1/chat/stream",
            json={"request_id": str(uuid4()), "message": "Observability with a $200 budget"},
        )
    )
    conversation = first[0]["conversation_id"]
    second = events(
        client.post(
            "/api/v1/chat/stream",
            json={
                "request_id": str(uuid4()),
                "conversation_id": conversation,
                "message": "That captures my needs; take the next step",
            },
        )
    )
    assert second[-1]["cost_usd"] and second[-1]["cost_usd"] > 0
    with Session(database) as session:
        research = next(r for r in session.scalars(select(ChatRun)) if r.report)
        per_call = sum(s["cost_usd"] for s in research.steps if s.get("cost_usd") is not None)
        # the understanding call is billed too, so the run total is at least the research calls
        assert research.usage["cost_micro_usd"] >= round(per_call * 1_000_000) - 1
        assert research.usage["cost_micro_usd"] == round(second[-1]["cost_usd"] * 1_000_000)


def test_a_run_can_record_more_than_five_thousand_steps(clients, database):
    from sqlalchemy import update
    from test_persistence import OWNER

    from vendor_intelligence.domain.chat_contracts import ChatRequest
    from vendor_intelligence.storage.chat_models import ChatRun
    from vendor_intelligence.storage.chat_store import ChatStore

    store = ChatStore(database)
    turn = store.prepare(OWNER, ChatRequest(request_id=uuid4(), message="A long run"), {})
    with Session(database) as session, session.begin():
        session.execute(
            update(ChatRun)
            .where(ChatRun.id == turn.run_id)
            .values(steps=[{"call": index} for index in range(5000)])
        )
    store.record_step(OWNER, turn.run_id, {"call": 5000})
    store.record_step(OWNER, turn.run_id, {"call": 5001})
    with Session(database) as session:
        assert len(session.get(ChatRun, turn.run_id).steps) == 5002
