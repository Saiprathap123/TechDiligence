import asyncio
import json
from types import SimpleNamespace

from test_research_workflow import Model, Sources, intake

from vendor_intelligence.agents import researcher as researcher_agent
from vendor_intelligence.agents.researcher import (
    RECENT_TURNS,
    PassageStore,
    Workspace,
    build_messages,
    run_tool,
)
from vendor_intelligence.domain.contracts import Candidate, Requirement
from vendor_intelligence.graph.state import ResearchContext
from vendor_intelligence.graph.workflow import research_graph
from vendor_intelligence.limits import Limits
from vendor_intelligence.tools.fetch import Page

LONG = (
    "Overview of the product and its history. " * 20
    + "Data retention is configurable up to 90 days on paid plans. "
    + "Billing is monthly. " * 20
    + "Self-hosting is available with Docker and Kubernetes. "
)


def page(url="https://example.com/docs", text=LONG):
    return Page(url, text, "a" * 64, "official_documentation")


def test_passages_are_numbered_ranked_and_only_shown_ones_count_as_seen():
    store = PassageStore()
    page_id = store.add(page())
    found = store.find(page_id, ["data retention days"])
    assert found and "retention" in found[0]["text"]
    assert found[0]["passage_id"] in store.seen
    assert store.passage("p1:9999") is None and store.passage("p9:0") is None
    read = store.read(page_id, 0, 2)
    assert [item["passage_id"] for item in read] == ["p1:0", "p1:1"]
    unseen = f"p1:{store.count(page_id) - 1}"
    assert unseen not in store.seen


class LongSources(Sources):
    async def fetch(self, url, name):
        return page(url)


def runtime():
    return SimpleNamespace(context=SimpleNamespace(sources=LongSources()))


def state(**extra):
    workspace = Workspace()
    workspace.known_hosts.add("example.com")
    return {
        "candidate": Candidate(id="v1", name="Vendor", vendor="Vendor", query="vendor docs"),
        "requirements": [
            Requirement(id="r1", text="Retention of 90 days", kind="constraint"),
            Requirement(id="r2", text="Self-hosting", kind="preference"),
        ],
        "workspace": workspace,
        "steps": 1,
        **extra,
    }


def test_tools_ground_findings_in_passages_the_agent_actually_read():
    async def run():
        current, rt = state(), runtime()
        result, _ = await run_tool("fetch_pages", {"urls": ["https://evil.test/x"]}, current, rt)
        assert "Only URLs on hosts" in result["pages"][0]["error"]
        result, _ = await run_tool(
            "fetch_pages", {"urls": ["https://example.com/docs"]}, current, rt
        )
        page_id = result["pages"][0]["page_id"]
        record = {
            "requirement_id": "r1",
            "claim": "Retention is up to 90 days.",
            "verdict": "met",
            "passage_ids": [f"{page_id}:0"],
        }
        rejected, _ = await run_tool("record_finding", record, current, rt)
        assert "not been shown" in rejected["error"]
        found, _ = await run_tool(
            "find_in_page", {"page_id": page_id, "queries": ["retention"]}, current, rt
        )
        record["passage_ids"] = [found["passages"][0]["passage_id"]]
        accepted, _ = await run_tool("record_finding", record, current, rt)
        assert accepted == {"recorded": "r1"}
        for bad in (
            {**record, "requirement_id": "r9"},
            {**record, "verdict": "conflicting"},
            {**record, "verdict": "maybe"},
            {**record, "verdict": "met", "passage_ids": []},
        ):
            assert "error" in (await run_tool("record_finding", bad, current, rt))[0]
        assert list(current["workspace"].ledger) == ["r1"]

    asyncio.run(run())


def test_context_is_rebuilt_small_so_old_tool_output_is_not_resent():
    current = state()
    workspace = current["workspace"]
    for index in range(10):
        workspace.turns.append(
            {
                "assistant": {"role": "assistant", "content": "", "tool_calls": []},
                "tools": [
                    {"role": "tool", "name": "x", "tool_call_id": str(index), "content": "z"}
                ],
            }
        )
        workspace.progress.append(f"{index}. step")
    messages = build_messages(current)
    assert len(messages) == 1 + 2 * RECENT_TURNS
    task = messages[0]["content"]
    assert "9. step" in task and "Not yet recorded: r1, r2" in task


def test_progress_events_stream_from_inside_the_agent_graph():
    async def run():
        context = ResearchContext(Model(), Sources())
        stages = []
        async for event in research_graph.astream(
            {"intake": intake(), "bundles": []}, context=context, stream_mode="custom"
        ):
            if event.get("type") == "stage":
                stages.append(event["message"])
        joined = "\n".join(stages)
        assert "search_web" in joined and "fetch_pages" in joined and "record_finding" in joined

    asyncio.run(run())


def test_a_runaway_agent_is_stopped_by_the_step_guard(monkeypatch):
    monkeypatch.setattr(researcher_agent, "LIMITS", Limits(agent_max_steps=4))

    class Wanderer(Model):
        count = 0

        async def agent_step(self, system, messages, tools):
            Wanderer.count += 1
            call = ("search_web", {"queries": [f"query {Wanderer.count}"]})
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{Wanderer.count}",
                        "type": "function",
                        "function": {"name": call[0], "arguments": json.dumps(call[1])},
                    }
                ],
            }
            return message, {}

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Wanderer(), Sources())
        )
        report = result["report"]
        assert any("step guard" in item for item in report.limitations)
        assert all(row.verdict == "unknown" for row in report.findings)

    asyncio.run(run())


def test_repeating_the_same_call_ends_the_loop():
    class Looper(Model):
        async def agent_step(self, system, messages, tools):
            message = {
                "role": "assistant",
                "content": "",
                "tool_calls": [
                    {
                        "id": f"c{len(messages)}-{id(messages)}",
                        "type": "function",
                        "function": {"name": "search_web", "arguments": '{"queries": ["same"]}'},
                    }
                ],
            }
            return message, {}

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Looper(), Sources())
        )
        assert any("repeated the same call" in item for item in result["report"].limitations)

    asyncio.run(run())


def test_a_model_that_never_calls_tools_ends_without_hanging():
    class Chatty(Model):
        async def agent_step(self, system, messages, tools):
            return {"role": "assistant", "content": "I think it is fine."}, {}

    async def run():
        result = await research_graph.ainvoke(
            {"intake": intake(), "bundles": []}, context=ResearchContext(Chatty(), Sources())
        )
        assert any("stopped without finishing" in item for item in result["report"].limitations)

    asyncio.run(run())


def test_a_single_string_where_a_list_is_expected_is_one_item_not_characters():
    async def run():
        current, rt = state(), runtime()
        fetched, _ = await run_tool(
            "fetch_pages", {"urls": "https://example.com/docs"}, current, rt
        )
        page_id = fetched["pages"][0]["page_id"]
        found, note = await run_tool(
            "find_in_page", {"page_id": page_id, "queries": "data retention"}, current, rt
        )
        assert "'data retention'" in note and found["passages"]
        assert "retention" in found["passages"][0]["text"]
        searched, _ = await run_tool("search_web", {"queries": "pricing"}, current, rt)
        assert [item["query"] for item in searched["results"]] == ["pricing"]

    asyncio.run(run())


def test_pages_with_runs_of_whitespace_do_not_produce_blank_passages():
    store = PassageStore()
    page_id = store.add(page(text="Alpha. " + " " * 2000 + " Retention is 30 days."))
    assert all(item["text"].strip() for item in store.read(page_id, 0, 6))


def test_price_plans_are_grounded_and_their_driver_must_be_a_stated_quantity():
    async def run():
        current, rt = state(drivers=["traces"]), runtime()
        fetched, _ = await run_tool(
            "fetch_pages", {"urls": ["https://example.com/docs"]}, current, rt
        )
        page_id = fetched["pages"][0]["page_id"]
        plan = {"name": "Core", "base_price_usd": 29, "driver": "traces", "overage_usd": 8,
                "overage_per_units": 100000, "passage_ids": [f"{page_id}:0"]}
        unseen, _ = await run_tool("record_price_plan", plan, current, rt)
        assert "Cite the passages" in unseen["error"]
        await run_tool("read_passages", {"page_id": page_id, "start": 0, "count": 1}, current, rt)
        wrong, _ = await run_tool("record_price_plan", {**plan, "driver": "bookings"}, current, rt)
        assert "driver must be one of" in wrong["error"]
        negative_plan = {**plan, "base_price_usd": -1}
        negative, _ = await run_tool("record_price_plan", negative_plan, current, rt)
        assert "Invalid plan" in negative["error"]
        accepted, _ = await run_tool("record_price_plan", plan, current, rt)
        assert accepted == {"recorded_plan": "Core"}
        assert list(current["workspace"].plans) == ["Core"]

    asyncio.run(run())
