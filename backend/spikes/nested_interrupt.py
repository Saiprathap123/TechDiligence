"""Spike: can a node deep inside the research graph ask a human, and does the answer continue the run?

Offline. The shape mirrors ours: a parent graph whose node runs a child graph with a nested stream
(like `execute_research` runs `research_graph`). The child's `ask` node calls interrupt(); earlier
child steps and the parent's own steps must not repeat when the answer arrives.
    uv run python spikes/nested_interrupt.py
"""

import asyncio
from collections import Counter
from typing import Annotated, TypedDict
import operator

from langgraph.checkpoint.memory import InMemorySaver
from langgraph.config import get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.types import Command, interrupt

runs: Counter[str] = Counter()


class Child(TypedDict, total=False):
    notes: Annotated[list[str], operator.add]
    answer: str


async def research(state: Child) -> dict:
    runs["child.research"] += 1  # the expensive step
    return {"notes": ["found something ambiguous"]}


async def ask(state: Child) -> dict:
    runs["child.ask (runs from the top again on resume)"] += 1
    answer = interrupt({"question": "Which edition do you mean?", "options": ["cloud", "self-hosted"]})
    return {"answer": answer}


async def conclude(state: Child) -> dict:
    runs["child.conclude"] += 1
    return {"notes": [f"user said {state['answer']}"]}


def child_graph():
    b = StateGraph(Child)
    b.add_node("research", research)
    b.add_node("ask", ask)
    b.add_node("conclude", conclude)
    b.add_edge(START, "research")
    b.add_edge("research", "ask")
    b.add_edge("ask", "conclude")
    b.add_edge("conclude", END)
    return b.compile()  # no checkpointer of its own: it inherits the parent's


child = child_graph()


class Parent(TypedDict, total=False):
    result: list[str]


async def run_child(state: Parent) -> dict:
    runs["parent.run_child (node restarts from the top on resume)"] += 1
    notes: list[str] = []
    writer = get_stream_writer()
    async for chunk in child.astream({"notes": []}, stream_mode="values"):
        notes = chunk.get("notes", notes)
        writer({"progress": len(notes)})
    return {"result": notes}


def parent_graph(saver):
    b = StateGraph(Parent)
    b.add_node("run_child", run_child)
    b.add_edge(START, "run_child")
    b.add_edge("run_child", END)
    return b.compile(checkpointer=saver)


async def main() -> None:
    graph = parent_graph(InMemorySaver())
    config = {"configurable": {"thread_id": "t1"}}
    print("-- first run")
    interrupts = []
    try:
        async for mode, chunk in graph.astream({}, config, stream_mode=["custom", "updates"], durability="sync"):
            if mode == "updates" and "__interrupt__" in chunk:
                interrupts = chunk["__interrupt__"]
            print("  ", mode, str(chunk)[:110])
    except BaseException as error:
        print("   raised:", type(error).__name__)
    state = await graph.aget_state(config)
    print("paused? next =", state.next)
    pending = [i for task in state.tasks for i in task.interrupts]
    print("pending interrupts:", [(i.id[:8], i.value) for i in pending])
    print("-- resume with the answer")
    async for mode, chunk in graph.astream(Command(resume="self-hosted"), config, stream_mode=["custom", "updates"], durability="sync"):
        print("  ", mode, str(chunk)[:110])
    final = await graph.aget_state(config)
    print("done? next =", final.next, "| result =", final.values.get("result"))
    print("-- how often each step ran")
    for name, count in runs.items():
        print(f"   {count}x {name}")


asyncio.run(main())
