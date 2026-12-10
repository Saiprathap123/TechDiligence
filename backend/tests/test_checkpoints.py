import asyncio
import logging
from collections import Counter
from uuid import uuid4

from langgraph.checkpoint.memory import InMemorySaver
from test_exports import make_report
from test_followup import answer as scripted_answer
from test_followup import faithful, session
from test_research_workflow import Model, Sources, intake

from vendor_intelligence.agents.chat import ChatContext, build_chat_graph
from vendor_intelligence.domain.chat_contracts import ChatMessage
from vendor_intelligence.domain.intake import UnderstandingDecision
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.storage.checkpoints import (
    allowed_state_types,
    checkpoint_serde,
    thread_config,
)

CONFIRM = UnderstandingDecision(intent="confirm", brief=None, reply="")
QUESTION = UnderstandingDecision(intent="respond", brief=None, reply="")


class Crash(BaseException):
    """Not an Exception, so nothing in the graph swallows it: a killed process."""


class Provider(Model):
    """Scripted chat model. `crash_in` names a task that kills the process once."""

    def __init__(self, decision=CONFIRM, crash_in=None, answers=()):
        self.decision, self.crash_in, self.answers = decision, crash_in, list(answers)
        self.calls: Counter[str] = Counter()

    async def understand(self, messages, state):
        self.calls["understand"] += 1
        return self.decision, {}

    async def generate(self, task, data, schema):
        self.calls[task] += 1
        if task == self.crash_in:
            self.crash_in = None
            raise Crash("simulated crash")
        if task == "answer_question":
            return self.answers.pop(0), {}
        if task == "verify_answer":
            return faithful(), {}
        return await super().generate(task, data, schema)

    async def agent_step(self, system, messages, tools):
        self.calls["agent_step"] += 1
        return await super().agent_step(system, messages, tools)


def context(provider, sources=None):
    return ChatContext(provider, ResearchContext(provider, sources or Sources()))


def saver():
    return InMemorySaver(serde=checkpoint_serde())


def first_turn(state=None):
    state = state or intake().model_copy(update={"phase": "awaiting_confirmation"})
    return {
        "messages": [ChatMessage(role="user", content="go")],
        "intake": state,
        "followup": False,
    }


async def run(graph, payload, config, ctx):
    events = []
    # Synchronous durability, exactly as the API runs signed-in turns.
    async for event in graph.astream(
        payload, config, context=ctx, stream_mode="custom", durability="sync"
    ):
        events.append(event)
    return events


def test_a_run_killed_in_the_writer_resumes_there_and_repeats_no_research():
    async def scenario():
        memory = saver()
        graph = build_chat_graph(memory)
        config = thread_config(uuid4())
        crashing = Provider(crash_in="synthesize")
        try:
            await run(graph, first_turn(), config, context(crashing))
        except BaseException as error:
            assert isinstance(error, Crash)
        snapshot = await graph.aget_state(config)
        assert (
            snapshot.next == ("research",) and snapshot.values["intake"].phase == "research_ready"
        )
        # A new process: nothing in memory survives, only what the checkpointer saved.
        fresh = Provider()
        await run(graph, None, config, context(fresh))
        return crashing.calls, fresh.calls, await graph.aget_state(config)

    before, after, snapshot = asyncio.run(scenario())
    assert before["agent_step"] == 10 and before["verify"] == 2 and before["plan"] == 1
    assert dict(after) == {"synthesize": 1, "verify_recommendation": 1}
    assert snapshot.next == () and snapshot.values["intake"].phase == "report_review"
    assert snapshot.values["intake"].report_id is not None


def test_each_conversation_is_its_own_thread():
    async def scenario():
        graph = build_chat_graph(saver())
        one, two = thread_config(uuid4()), thread_config(uuid4())
        await run(graph, first_turn(), one, context(Provider()))
        a = await graph.aget_state(one)
        b = await graph.aget_state(two)
        return a, b

    a, b = asyncio.run(scenario())
    assert a.values["intake"].phase == "report_review"
    assert not b.values  # a thread nobody has written to is empty, not someone else's state


def test_a_new_message_after_a_crash_starts_fresh_instead_of_resuming_the_old_run():
    async def scenario():
        graph = build_chat_graph(saver())
        config = thread_config(uuid4())
        try:
            await run(graph, first_turn(), config, context(Provider(crash_in="synthesize")))
        except BaseException:
            pass
        report = make_report()
        state = session(report)
        later = Provider(decision=QUESTION, answers=[scripted_answer()])
        payload = {
            "messages": [ChatMessage(role="user", content="Why Alpha?")],
            "intake": state,
            "report": report,
            "followup": False,
        }
        events = await run(graph, payload, config, context(later))
        return later.calls, events, await graph.aget_state(config)

    calls, events, snapshot = asyncio.run(scenario())
    assert calls["plan"] == 0 and calls["agent_step"] == 0  # the old research was not resumed
    assert calls["answer_question"] == 1 and snapshot.next == ()
    assert any(e.get("type") == "delta" for e in events)


def test_a_follow_up_does_not_send_the_next_turn_to_the_answer_step():
    async def scenario():
        graph = build_chat_graph(saver())
        config = thread_config(uuid4())
        report = make_report()
        state = session(report)

        def payload(text):
            return {
                "messages": [ChatMessage(role="user", content=text)],
                "intake": state,
                "report": report,
                "followup": False,  # the API sends this every turn
            }

        asks = Provider(decision=QUESTION, answers=[scripted_answer()])
        await run(graph, payload("Why Alpha?"), config, context(asks))
        assert (await graph.aget_state(config)).values["followup"] is True
        accepts = Provider(decision=CONFIRM)
        events = await run(graph, payload("Looks good, accept"), config, context(accepts))
        return accepts.calls, events

    calls, events = asyncio.run(scenario())
    assert calls["answer_question"] == 0
    assert any("accepted" in e.get("text", "") for e in events)


def test_saved_state_holds_no_fetched_page_text():
    marker = "FETCHED-PAGE-FILLER"
    filler = "\n\n".join(f"{marker} {i} " + "x" * 400 for i in range(40))

    class LongPages(Sources):
        async def fetch(self, url, name):
            from vendor_intelligence.tools.fetch import Page

            return Page(
                url, "Self-hosting is supported.\n\n" + filler, "a" * 64, "official_documentation"
            )

    async def scenario():
        memory = saver()
        graph = build_chat_graph(memory)
        await run(graph, first_turn(), thread_config(uuid4()), context(Provider(), LongPages()))
        return memory

    memory = asyncio.run(scenario())
    saved = b"".join(value[1] for value in memory.blobs.values())
    saved += b"".join(
        part
        for entries in memory.storage.values()
        for item in entries.values()
        for entry in item.values()
        for part in (entry[0][1],)
    )
    # What is saved of the page is the evidence excerpt and its 600 character window: a few of
    # the 40 paragraphs the researcher read. The rest of the page is saved nowhere.
    import re

    kept = {int(n) for n in re.findall(rf"{marker} (\d+) ".encode(), saved)}
    assert kept and max(kept) <= 3
    assert len(saved) < 100_000  # about 30 small checkpoints, not a copy of every page


def test_our_state_types_are_registered_so_the_serializer_reads_them_without_warning(caplog):
    names = {name for _, name in allowed_state_types()}
    assert {"Bundle", "IntakeState", "Report", "RunSummary", "ChatMessage", "Evidence"} <= names

    async def scenario():
        graph = build_chat_graph(saver())
        config = thread_config(uuid4())
        await run(graph, first_turn(), config, context(Provider()))
        return await graph.aget_state(config)

    with caplog.at_level(logging.WARNING):
        snapshot = asyncio.run(scenario())
    assert snapshot.values["intake"].phase == "report_review"
    assert "unregistered" not in caplog.text.lower()


def test_research_under_synchronous_durability_still_finds_and_verifies_evidence():
    async def scenario():
        graph = build_chat_graph(saver())
        events = await run(graph, first_turn(), thread_config(uuid4()), context(Provider()))
        return [e for e in events if e.get("type") == "report"][0]["report"], events

    report, events = asyncio.run(scenario())
    assert [
        (f["vendor_id"], f["verdict"]) for f in report["findings"] if f["requirement_id"] != "cost"
    ] == [
        ("v1", "met"),
        ("v2", "unknown"),
    ]
    assert sum(e.get("message", "").startswith("Verifier:") for e in events) == 2
    assert not any("research incomplete" in item for item in report["limitations"])


def test_a_run_that_fails_with_an_ordinary_error_is_resumable_once_the_cause_is_gone():
    import httpx
    from groq import RateLimitError

    class QuotaOnce(Provider):
        async def generate(self, task, data, schema):
            if task == "plan" and not getattr(self, "spent", False):
                self.spent = True
                raise RateLimitError(
                    "quota",
                    body=None,
                    response=httpx.Response(
                        429, request=httpx.Request("POST", "https://api.groq.com")
                    ),
                )
            return await super().generate(task, data, schema)

    async def scenario():
        graph = build_chat_graph(saver())
        config = thread_config(uuid4())
        failing = QuotaOnce()
        try:
            await run(graph, first_turn(), config, context(failing))
        except RateLimitError:
            pass
        stopped = await graph.aget_state(config)
        recovered = Provider()
        events = await run(graph, None, config, context(recovered))
        return stopped, recovered.calls, events, await graph.aget_state(config)

    stopped, calls, events, final = asyncio.run(scenario())
    assert stopped.next == ("research",)  # the thread says what is left to do
    assert calls["plan"] == 1 and calls["synthesize"] == 1 and "understand" not in calls
    assert final.next == () and final.values["intake"].phase == "report_review"
    assert any(e.get("type") == "report" for e in events)
