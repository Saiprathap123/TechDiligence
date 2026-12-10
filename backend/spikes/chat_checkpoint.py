"""Spike: does the research run, a subgraph inside the chat graph's node, resume after a crash?

Offline (test doubles, no model calls). Run from backend/:  uv run python spikes/chat_checkpoint.py
The chat graph is compiled with a checkpointer and run on one thread. The process "dies" inside
the writer. A fresh context then resumes the same thread. If the subgraph inherits the checkpointer,
only the writer reruns; if not, the whole research run starts again.
"""

import asyncio
import sys
from collections import Counter
from pathlib import Path
from uuid import uuid4

sys.path.insert(0, str(Path(__file__).resolve().parents[1] / "tests"))

from langgraph.checkpoint.memory import InMemorySaver  # noqa: E402
from test_research_workflow import Model, Sources, intake  # noqa: E402

from vendor_intelligence.agents.chat import ChatContext, build_chat_graph  # noqa: E402
from vendor_intelligence.domain.chat_contracts import ChatMessage  # noqa: E402
from vendor_intelligence.domain.intake import UnderstandingDecision  # noqa: E402
from vendor_intelligence.graph.state import ResearchContext  # noqa: E402


class Crash(BaseException):
    """Not an Exception: nothing in the graph swallows it, like a killed process."""


calls: Counter[str] = Counter()
armed = {"crash": True}


class Provider(Model):
    async def understand(self, messages, state):
        calls["understand"] += 1
        return UnderstandingDecision(intent="confirm", brief=None, reply=""), {}

    async def generate(self, task, data, schema):
        calls[task] += 1
        if task == "synthesize" and armed["crash"]:
            armed["crash"] = False
            raise Crash("simulated crash")
        return await super().generate(task, data, schema)

    async def agent_step(self, system, messages, tools):
        calls["agent_step"] += 1
        return await super().agent_step(system, messages, tools)


def context() -> ChatContext:
    provider = Provider()
    return ChatContext(provider, ResearchContext(provider, Sources()))


async def main() -> None:
    saver = InMemorySaver()
    graph = build_chat_graph(saver)
    config = {"configurable": {"thread_id": str(uuid4())}}
    state = intake().model_copy(update={"phase": "awaiting_confirmation"})
    first_input = {"messages": [ChatMessage(role="user", content="go")], "intake": state}
    try:
        async for _ in graph.astream(first_input, config, context=context(), stream_mode="custom"):
            pass
    except BaseException as error:
        print("first run stopped:", type(error).__name__)
    before = dict(calls)
    snapshot = await graph.aget_state(config)
    print("thread state next:", snapshot.next, "| phase:", snapshot.values["intake"].phase)
    calls.clear()
    async for _ in graph.astream(None, config, context=context(), stream_mode="custom"):
        pass
    after = dict(calls)
    snapshot = await graph.aget_state(config)
    print("calls before the crash:", before)
    print("calls after the resume :", after)
    saved = sum(len(v[1]) for v in saver.blobs.values())
    names = sorted({k[2] for k in saver.blobs})
    print("checkpoint blobs:", len(saver.blobs), "| total bytes:", saved)
    print("channels saved:", names[:14])
    print("finished, next:", snapshot.next, "| phase:", snapshot.values["intake"].phase,
          "| report:", snapshot.values["intake"].report_id is not None)


asyncio.run(main())
