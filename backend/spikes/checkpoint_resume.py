"""Spike: can the research graph run under a LangGraph checkpointer, and resume after a crash?

Offline: uses the test doubles, no model calls. Run from backend/:
    uv run python spikes/checkpoint_resume.py
Reports whether the state serialises, how large each checkpoint is, and which nodes run again
when a run that failed in `synthesize` is resumed on the same thread.
"""

import asyncio
import sys
import warnings
from collections import Counter
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from test_research_workflow import Model, Sources, intake  # noqa: E402

from vendor_intelligence.graph.state import ResearchContext  # noqa: E402
from vendor_intelligence.graph.workflow import build_research_graph  # noqa: E402


class Crash(BaseException):
    """Not an Exception, so no handler in the graph swallows it, like a killed process."""


class Crashes(Model):
    """Fails the first time the writer asks for a recommendation, like a process dying."""

    boom = True

    async def generate(self, task, data, schema):
        if task == "synthesize" and Crashes.boom:
            Crashes.boom = False
            raise Crash("simulated crash")
        return await super().generate(task, data, schema)


async def main() -> None:
    saver = InMemorySaver()
    graph = build_research_graph(checkpointer=saver)
    config = {"configurable": {"thread_id": str(uuid4())}}
    model = Crashes()
    calls: Counter[str] = Counter()

    class Counting(Crashes):
        async def generate(self, task, data, schema):
            calls[task] += 1
            return await super().generate(task, data, schema)

        async def agent_step(self, system, messages, tools):
            calls["agent_step"] += 1
            return await super().agent_step(system, messages, tools)

    model = Counting()
    context = ResearchContext(model, Sources())
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        try:
            await graph.ainvoke({"intake": intake(), "bundles": []}, config, context=context)
        except BaseException as error:  # the simulated crash
            print("first run stopped:", type(error).__name__)
        first = dict(calls)
        snapshot = await graph.aget_state(config)
        print("checkpointed, next nodes:", snapshot.next)
        checkpoints = [c async for c in saver.alist(config)]
        sizes = [len(saver.serde.dumps_typed(c.checkpoint)[1]) for c in checkpoints]
        print("checkpoints:", len(checkpoints), "largest checkpoint bytes:", max(sizes))
        calls.clear()
        # A new process would build a fresh context: nothing in memory survives.
        context = ResearchContext(Counting(), Sources())
        result = await graph.ainvoke(None, config, context=context)
    print("calls before the crash:", first)
    print("calls after resume   :", dict(calls))
    print("report produced:", result["report"].decision, "| findings:", len(result["report"].findings))
    print("serialisation warnings:", sorted({str(w.message)[:110] for w in caught})[:4])


asyncio.run(main())
