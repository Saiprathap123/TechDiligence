"""Spike: how LangGraph 1.2 error handlers and idle timeouts behave in our graph shape."""
import asyncio, operator
from dataclasses import dataclass
from typing import Annotated, TypedDict
from langgraph.errors import NodeError
from langgraph.graph import END, START, StateGraph
from langgraph.runtime import Runtime
from langgraph.types import Command, Send, TimeoutPolicy

@dataclass
class Ctx:
    partial: dict

class S(TypedDict, total=False):
    item: str
    bundles: Annotated[list[str], operator.add]
    after: list[str]

async def work(state: S, runtime: Runtime[Ctx]):
    runtime.context.partial[state["item"]] = f"partial-{state['item']}"
    if state["item"] == "boom":
        raise RuntimeError("worker failed")
    if state["item"] == "hang":
        await asyncio.sleep(30)
    return {"bundles": [f"done-{state['item']}"]}

def handler(state: S, error: NodeError, runtime: Runtime[Ctx]):
    return Command(update={"bundles": [f"recovered-{state['item']}:{runtime.context.partial.get(state['item'])}:{type(error.error).__name__}"]})

async def after(state: S):
    return {"after": list(state["bundles"])}

def fan(state):
    return [Send("work", {"item": i}) for i in ("ok", "boom", "hang")]

b = StateGraph(S, context_schema=Ctx)
b.add_node("work", work, error_handler=handler, timeout=TimeoutPolicy(idle_timeout=1.0))
b.add_node("after", after)
b.add_node("start", lambda s: {})
b.add_edge(START, "start")
b.add_conditional_edges("start", fan, ["work"])
b.add_edge("work", "after")
b.add_edge("after", END)
g = b.compile()

async def main():
    ctx = Ctx(partial={})
    out = await g.ainvoke({}, context=ctx)
    print("bundles:", sorted(out["bundles"]))
    print("after ran with:", sorted(out.get("after", [])))
asyncio.run(main())
