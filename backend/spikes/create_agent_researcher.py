"""Spike (not production code): the researcher rebuilt on LangChain's create_agent.

Only the loop and context handling differ from researcher_agent.py. The tools are generated
from the very same definitions (names, descriptions, JSON schemas) and executed by the same
run_tool, so any difference in results comes from the framework.
"""

import json
import os
import time
from dataclasses import dataclass, field
from types import SimpleNamespace
from typing import Any

from langchain.agents import create_agent
from langchain.agents.middleware import (
    ClearToolUsesEdit,
    ContextEditingMiddleware,
    ModelCallLimitMiddleware,
)
from langchain_aws import ChatAnthropicBedrock
from langchain_core.messages import AIMessage, HumanMessage, SystemMessage
from langchain_core.tools import StructuredTool

from vendor_intelligence.graph.workflow import PROMPTS
from vendor_intelligence.domain.contracts import Candidate, Requirement
from vendor_intelligence.tools.sources import ResearchSources
from vendor_intelligence.agents.researcher import TOOLS, Workspace, run_tool


@dataclass
class SpikeContext:
    candidate: Candidate
    requirements: list[Requirement]
    sources: ResearchSources
    workspace: Workspace = field(default_factory=Workspace)
    drivers: list[str] = field(default_factory=list)
    trace: list[str] = field(default_factory=list)
    started: float = field(default_factory=time.monotonic)


def make_tools(ctx: SpikeContext) -> list[StructuredTool]:
    """One LangChain tool per existing tool definition, bound to this run's context."""

    def build(spec: dict[str, Any]) -> StructuredTool:
        name = spec["function"]["name"]

        async def run(**arguments: Any) -> str:
            state = {
                "candidate": ctx.candidate,
                "requirements": ctx.requirements,
                "workspace": ctx.workspace,
                "drivers": ctx.drivers,
                "steps": len(ctx.trace),
            }
            if name == "finish":
                ctx.trace.append(f"[{time.monotonic() - ctx.started:5.1f}s] finish")
                return "finished"
            result, note = await run_tool(
                name, arguments, state, SimpleNamespace(context=ctx)  # type: ignore[arg-type]
            )
            ctx.trace.append(f"[{time.monotonic() - ctx.started:5.1f}s] {note}")
            return json.dumps(result, ensure_ascii=False)

        return StructuredTool(
            name=name,
            description=spec["function"]["description"],
            args_schema=spec["function"]["parameters"],
            coroutine=run,
            return_direct=name == "finish",
        )

    return [build(spec) for spec in TOOLS]


def build_agent(
    ctx: SpikeContext, *, cache: bool = False, clear_trigger: int = 30_000
) -> Any:
    model = ChatAnthropicBedrock(
        model=os.environ.get("BEDROCK_MODEL_ID", "global.anthropic.claude-sonnet-5-5"),
        region_name=os.environ.get("AWS_REGION") or os.environ.get("AWS_DEFAULT_REGION"),
        max_tokens=8000,
        thinking={"type": "between_tools"},
        output_config={"effort": "medium"},
    )
    system: Any = PROMPTS["researcher_agent"]
    if cache:
        system = SystemMessage(
            content=[
                {
                    "type": "text",
                    "text": PROMPTS["researcher_agent"],
                    "cache_control": {"type": "ephemeral"},
                }
            ]
        )
    return create_agent(
        model=model,
        tools=make_tools(ctx),
        system_prompt=system,
        middleware=[
            ContextEditingMiddleware(
                edits=[
                    ClearToolUsesEdit(
                        trigger=clear_trigger,
                        keep=4,
                        exclude_tools=("record_finding", "record_price_plan"),
                        placeholder="[older tool output cleared; shown passage ids stay citable]",
                    )
                ]
            ),
            ModelCallLimitMiddleware(run_limit=80, exit_behavior="end"),
        ],
    )


def task_text(
    candidate: Candidate,
    requirements: list[Requirement],
    context: list[str],
    usage_lines: list[str],
) -> str:
    lines = [
        f"Candidate: {candidate.name} (vendor_id {candidate.id}; published by "
        f"{candidate.vendor}). Suggested search: {candidate.query}",
        "Requirements to research for this candidate only:",
    ]
    lines += [f"- {item.id} ({item.kind}): {item.text}" for item in requirements]
    if context:
        lines += ["Buyer context (background, NOT requirements):", *[f"- {c}" for c in context]]
    if usage_lines:
        lines += [
            "Buyer usage per month, computed by code from the buyer's own numbers:",
            *[f"- {u}" for u in usage_lines],
        ]
    lines.append("Call the next tool; call finish when every requirement has a finding.")
    return "\n".join(lines)


async def run_spike(
    candidate: Candidate,
    requirements: list[Requirement],
    context: list[str],
    usage_lines: list[str],
    drivers: list[str],
    *,
    cache: bool = False,
    clear_trigger: int = 30_000,
) -> tuple[SpikeContext, dict[str, int]]:
    ctx = SpikeContext(
        candidate=candidate,
        requirements=requirements,
        sources=ResearchSources(),
        drivers=drivers,
    )
    agent = build_agent(ctx, cache=cache, clear_trigger=clear_trigger)
    result = await agent.ainvoke(
        {"messages": [HumanMessage(task_text(candidate, requirements, context, usage_lines))]},
        config={"recursion_limit": 400},
    )
    usage = {"input": 0, "output": 0, "cache_read": 0, "cache_creation": 0, "model_calls": 0}
    for message in result["messages"]:
        if isinstance(message, AIMessage) and message.usage_metadata:
            meta = message.usage_metadata
            usage["input"] += meta["input_tokens"]
            usage["output"] += meta["output_tokens"]
            details = meta.get("input_token_details", {})
            usage["cache_read"] += details.get("cache_read", 0)
            usage["cache_creation"] += details.get("cache_creation", 0)
            usage["model_calls"] += 1
    return ctx, usage
