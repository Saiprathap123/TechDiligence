"""The researcher node: one candidate, one tool loop, one evidence bundle."""

import warnings
from datetime import UTC, datetime
from typing import Any

from langgraph.config import get_stream_writer
from langgraph.runtime import Runtime

from vendor_intelligence.agents.researcher import (
    Workspace,
    agent_config,
    build_researcher_graph,
)
from vendor_intelligence.domain.contracts import (
    Candidate,
    Evidence,
    Finding,
)
from vendor_intelligence.domain.pricing import (
    monthly_quantities,
)
from vendor_intelligence.graph.state import (
    Bundle,
    ResearchContext,
    ResearchState,
    excerpt_context,
    stage,
)

# Setting durability on the stateless researcher graph is deliberate (see below); LangGraph then
# warns that it has no effect without a checkpointer, which is the point.
warnings.filterwarnings("ignore", message="`durability` has no effect when no checkpointer")
researcher_graph = build_researcher_graph(ResearchContext)


async def researcher(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    candidate = state["candidate"]
    stage(f"Researching {candidate.name}: starting research agent")
    workspace = runtime.context.workspaces.setdefault(candidate.id, Workspace())
    workspace.touched.clear()
    # The product and its company can have different official sites; verify both.
    known_as = getattr(runtime.context.sources, "known_as", None)
    if callable(known_as):
        known_as(candidate.vendor, candidate.name)
    writer = get_stream_writer()
    sources = runtime.context.sources
    orgs: list[str] = []
    if callable(getattr(sources, "official_github", None)):
        await sources.official_domains(candidate.vendor)  # type: ignore[attr-defined]
        orgs = list(sources.official_github(candidate.vendor))  # type: ignore[attr-defined]
    scenario = state.get("scenario")
    quantities, usage_notes = monthly_quantities(scenario) if scenario else ({}, {})
    usage_lines = list(usage_notes.values())
    if scenario and scenario.seats:
        usage_lines.append(f"seats: {scenario.seats} people")
    if scenario and scenario.budget_cap_usd_per_month is not None:
        usage_lines.append(
            f"spending limit: ${scenario.budget_cap_usd_per_month:,.0f} per month "
            f"(requirement {scenario.budget_requirement_id})"
        )
    # Events from a graph run inside a node do not reach the parent's stream by themselves,
    # so re-emit them. The workspace is shared by reference. A failure or a timeout is
    # handled by researcher_failed, which keeps whatever was already recorded.
    async for event in researcher_graph.astream(
        {
            "candidate": candidate,
            "requirements": state["requirements"],
            "workspace": workspace,
            "context": state.get("context", []),
            "usage_lines": usage_lines,
            "drivers": list(quantities),
            "computed_requirement_id": state.get("computed_requirement_id"),
            "github_orgs": orgs,
            "focus": state.get("focus", {}),
            "round": state.get("round", 0),
            "steps": 0,
            "status": "running",
        },
        agent_config(),
        context=runtime.context,
        stream_mode="custom",
        # This graph is stateless. Inheriting the parent's "sync" durability makes LangGraph wait
        # for a checkpoint write that a stateless graph never makes (1.2.25 raises an
        # AttributeError), so say explicitly that nothing is saved here.
        durability="async",
    ):
        writer(event)
    return {"bundles": [finish_bundle(candidate, workspace, runtime.context)]}


def finish_bundle(candidate: Candidate, workspace: Workspace, context: ResearchContext) -> Bundle:
    domain = getattr(context.sources, "verified_domains", {}).get(candidate.vendor.casefold())
    if domain:
        note = (
            f"{candidate.name}: official source verified automatically as {domain}; "
            "confirm this is the vendor's own domain."
        )
        if note not in workspace.notes:
            workspace.notes.append(note)
    if not workspace.store.pages and not workspace.limitations:
        reason = getattr(context.sources, "identity_errors", {}).get(candidate.vendor.casefold())
        workspace.limitations.append(
            f"{candidate.name}: no official source could be verified; findings remain unknown."
            + (f" {reason}" if reason else "")
        )
    return assemble_bundle(candidate, workspace)


def assemble_bundle(candidate: Candidate, workspace: Workspace) -> Bundle:
    """Turn the agent's ledger into evidence records holding exact retrieved excerpts."""
    store = workspace.store
    evidence: list[Evidence] = []
    evidence_by_passage: dict[str, str] = {}

    def cite(passage_ids: list[str]) -> list[str]:
        refs: list[str] = []
        for passage_id in passage_ids:
            found = store.passage(passage_id)
            if found is None:
                continue
            if passage_id in evidence_by_passage:
                refs.append(evidence_by_passage[passage_id])
                continue
            page, excerpt, offset = found
            key = f"{candidate.id}-e{len(evidence) + 1}"
            evidence_by_passage[passage_id] = key
            evidence.append(
                Evidence(
                    id=key,
                    vendor_id=candidate.id,
                    source_url=page.url,
                    source_type=page.source_type,
                    supporting_excerpt=excerpt,
                    retrieved_at=datetime.now(UTC),
                    source_published_at=None,
                    content_hash=page.content_hash,
                    excerpt_start=offset,
                )
            )
            refs.append(key)
        return refs

    findings = [
        Finding(
            requirement_id=requirement_id,
            claim=record["claim"],
            verdict=record["verdict"],
            vendor_id=candidate.id,
            evidence_ids=cite(record["passage_ids"]),
            verification_status="not_checked",
            verifier_reason="Awaiting independent verification.",
            confidence="limited",
        )
        for requirement_id, record in workspace.ledger.items()
    ]
    plans = [(plan, cite(plan.passage_ids)) for plan in workspace.plans.values()]
    pages = {page.url: page for page in store.pages.values()}
    contexts = {
        item.id: excerpt_context(pages[item.source_url], item)
        for item in evidence
        if item.source_url in pages
    }
    return Bundle(
        candidate,
        list(pages),
        contexts,
        evidence,
        findings,
        workspace.limitations,
        workspace.notes,
        plans,
        list(workspace.questions),
    )
