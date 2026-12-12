"""Run context, graph state and the shared evidence helpers."""

import asyncio
import operator
import time
from collections.abc import Awaitable, Callable
from dataclasses import dataclass, field
from typing import Annotated, Any, Protocol, TypedDict, TypeVar
from uuid import UUID, uuid4

from langgraph.config import get_stream_writer
from pydantic import BaseModel, ValidationError

from vendor_intelligence.agents.prompts import PROMPT_VERSION, PROMPTS
from vendor_intelligence.agents.researcher import (
    Workspace,
)
from vendor_intelligence.domain.contracts import (
    Candidate,
    CostEstimate,
    Evidence,
    Finding,
    FollowUp,
    Report,
    Requirement,
    ResearchPlan,
)
from vendor_intelligence.domain.intake import IntakeState
from vendor_intelligence.domain.pricing import (
    PricePlan,
    UsageScenario,
)
from vendor_intelligence.domain.questions import Question
from vendor_intelligence.domain.session import RunSummary
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.providers.errors import (
    BAD_REQUEST_ERRORS,
    QUOTA_ERRORS,
    TIMEOUT_ERRORS,
    ModelRefusal,
)
from vendor_intelligence.tools.fetch import Page
from vendor_intelligence.tools.search import ResearchSources

T = TypeVar("T", bound=BaseModel)


class ResearchModel(Protocol):
    """Provider-neutral model interface. Messages, tool schemas and assistant messages use
    one internal format (OpenAI-style dicts); each provider adapter translates."""

    model: str
    provider_name: str

    async def generate(
        self,
        task: str,
        data: dict[str, Any],
        schema: type[T],
    ) -> tuple[T, dict[str, int]]: ...

    async def agent_step(
        self,
        system: str,
        messages: list[dict[str, Any]],
        tools: list[dict[str, Any]],
    ) -> tuple[dict[str, Any], dict[str, int]]: ...


class SourceProvider(Protocol):
    async def search(self, query: str, candidate: str | None = None) -> list[str]: ...
    async def fetch(self, url: str, candidate: str) -> Page: ...


async def _no_record(entry: dict[str, Any]) -> None:
    pass


def failure_reason(error: Exception) -> str:
    if isinstance(error, QUOTA_ERRORS):
        return "The model quota or rate limit was reached; no retry or paid fallback."
    if isinstance(error, TIMEOUT_ERRORS):
        return "The model call timed out; no verified result was obtained."
    if isinstance(error, ModelRefusal):
        return "The model declined this request; no verified result was obtained."
    if isinstance(error, ValidationError):
        found = "; ".join(
            f"{'.'.join(str(part) for part in item['loc'])}: {item['type']}"
            for item in error.errors()[:3]
        )
        return f"The model response failed structured-output validation ({found})."
    if isinstance(error, BAD_REQUEST_ERRORS):
        return "The model response failed structured-output validation."
    if isinstance(error, ValueError):
        return "The execution budget or model-output validation prevented completion."
    return "The model or execution service was unavailable; no verified result was obtained."


@dataclass
class ResearchContext:
    model: ResearchModel
    sources: SourceProvider = field(default_factory=ResearchSources)
    record: Callable[[dict[str, Any]], Awaitable[None]] = _no_record
    owner: UUID | None = None
    # Whether this run may pause to ask the person something. Only a signed-in run can: a pause
    # needs saved state to continue from, and a guest's run keeps none.
    can_ask: bool = False
    calls: int = 0
    usage: dict[str, int] = field(default_factory=dict)
    cost_usd: float = 0.0
    semaphore: asyncio.Semaphore = field(
        default_factory=lambda: asyncio.Semaphore(LIMITS.model_concurrency)
    )
    quota_exhausted: bool = False
    # Each researcher's working state by candidate id, so a failed or timed-out researcher's
    # partial findings can still be recovered by its error handler.
    workspaces: dict[str, Workspace] = field(default_factory=dict)
    # Verified findings by (candidate, requirement) with the evidence signature they were
    # verified for, so a follow-up round re-verifies only what changed.
    verified: dict[tuple[str, str], tuple[tuple[Any, ...], Finding]] = field(default_factory=dict)

    async def _routed(
        self,
        task: str,
        invoke: Callable[[], Awaitable[tuple[Any, dict[str, int]]]],
        trace_input: Any = None,
    ) -> Any:
        """Record the routing decision before the call; trace, meter, price, classify failures."""
        from vendor_intelligence.observability.pricing import cost_of
        from vendor_intelligence.observability.tracing import trace_step

        if self.quota_exhausted:
            raise ValueError("Free model quota exhausted")
        self.calls += 1
        call_id = str(uuid4())
        route = {
            "call_id": call_id,
            "task_type": task,
            "selected_provider": getattr(self.model, "provider_name", "unknown"),
            "selected_model": self.model.model,
            "reason": "Configured evidence workflow model",
            "expected_capability": "tool use" if task == "researcher_step" else "structured output",
            "budget_class": "configured",
            "max_output_tokens": "provider_default",
            "prompt_version": PROMPT_VERSION,
            "policy_version": "research-routing-v1",
        }
        await self.record({**route, "status": "started"})
        started = time.perf_counter()
        try:
            with trace_step(self.owner, task, self.model.model) as trace:
                trace.input = (
                    trace_input  # set first, so a failed call still shows what it was given
                )
                try:
                    result, usage = await invoke()
                except Exception as error:
                    trace.metadata = {"error_class": type(error).__name__}
                    raise
                trace.update(usage)
                cost = cost_of(self.model.model, usage)
                trace.cost = cost
                trace.output = (
                    result.model_dump(mode="json") if isinstance(result, BaseModel) else result
                )
            for key, value in usage.items():
                self.usage[key] = self.usage.get(key, 0) + value
            spent = cost.total if cost else None
            self.cost_usd += spent or 0.0
            await self.record(
                {
                    "call_id": call_id,
                    "status": "completed",
                    "usage": usage,
                    "cost_usd": None if spent is None else round(spent, 6),
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                }
            )
            get_stream_writer()({"type": "usage", "usage": usage, "cost_usd": spent})
            return result
        except Exception as error:
            if isinstance(error, QUOTA_ERRORS):
                self.quota_exhausted = True
            await self.record(
                {
                    "call_id": call_id,
                    "status": "failed",
                    "error_code": type(error).__name__,
                    "latency_ms": int((time.perf_counter() - started) * 1000),
                }
            )
            raise

    async def call(self, task: str, data: dict[str, Any], schema: type[T]) -> T:
        async with self.semaphore:
            given = [
                {"role": "system", "content": PROMPTS[task]},
                {"role": "user", "content": data},
            ]
            result: T = await self._routed(
                task, lambda: self.model.generate(task, data, schema), given
            )
            return result

    @property
    def can_cite(self) -> bool:
        """Whether the configured model can write prose with native citations."""
        return callable(getattr(self.model, "narrate", None))

    async def narrate(
        self, documents: list[dict[str, Any]], instruction: str
    ) -> list[dict[str, Any]]:
        async with self.semaphore:
            blocks: list[dict[str, Any]] = await self._routed(
                "narrate",
                lambda: self.model.narrate(  # type: ignore[attr-defined]
                    PROMPTS["narrate"], documents, instruction
                ),
                {"system": PROMPTS["narrate"], "documents": documents, "instruction": instruction},
            )
            return blocks

    async def agent_call(
        self, messages: list[dict[str, Any]], tools: list[dict[str, Any]]
    ) -> dict[str, Any]:
        message: dict[str, Any] = await self._routed(
            "researcher_step",
            lambda: self.model.agent_step(PROMPTS["researcher_agent"], messages, tools),
            agent_step_input(messages),
        )
        return message


def agent_step_input(messages: list[dict[str, Any]]) -> dict[str, Any]:
    """What a researcher step added: the messages since its last reply. Sending the whole growing
    history with every step would repeat it up to 80 times; the first step also shows the prompt."""
    last = max(
        (i for i, item in enumerate(messages) if item.get("role") == "assistant"), default=-1
    )
    added: dict[str, Any] = {"messages": messages[last + 1 :]}
    return {"system": PROMPTS["researcher_agent"], **added} if last < 0 else added


@dataclass
class Bundle:
    """One candidate's research result. It is saved in checkpoints, so it carries no page text:
    `contexts` holds the few hundred characters around each excerpt that verification needs."""

    candidate: Candidate
    page_urls: list[str]
    contexts: dict[str, str]
    evidence: list[Evidence]
    findings: list[Finding]
    limitations: list[str]
    notes: list[str] = field(default_factory=list)
    plans: list[tuple[PricePlan, list[str]]] = field(default_factory=list)
    questions: list[Question] = field(default_factory=list)


def merge_bundles(left: list[Bundle], right: list[Bundle]) -> list[Bundle]:
    """A follow-up replaces a candidate's bundle; it never adds a second one."""
    merged = {item.candidate.id: item for item in left}
    merged.update({item.candidate.id: item for item in right})
    return list(merged.values())


class ResearchState(TypedDict, total=False):
    intake: IntakeState
    previous_runs: list[RunSummary]
    requirements: list[Requirement]
    plan: ResearchPlan
    candidate: Candidate
    bundles: Annotated[list[Bundle], merge_bundles]
    findings: list[Finding]
    report: Report
    context: list[str]
    scenario: UsageScenario | None
    estimates: list[CostEstimate]
    notes: Annotated[list[str], operator.add]
    # Gap loop: cells still unresolved after the latest verification, the ones before the
    # last follow-up, the lead's decisions, and the number of follow-up rounds dispatched.
    unresolved: list[str]
    prior_unresolved: list[str]
    follow_ups: list[FollowUp]
    round: int
    focus: dict[str, str]
    # The requirement whose finding code computes from verified prices instead of a researcher
    # recording it: the buyer's spending limit when they gave one, else the built-in cost row.
    computed_requirement_id: str | None
    # Questions already put to the person (normalised text) and the pauses so far.
    asked: list[str]
    ask_rounds: int


def stage(message: str) -> None:
    get_stream_writer()({"type": "stage", "message": message})


CONTEXT_WINDOW = 600  # characters either side of an excerpt that the verifier is shown


def excerpt_context(page: Page, item: Evidence) -> str:
    """Neighbouring source text for one excerpt, so the verifier sees its context cheaply."""
    if item.excerpt_start is None:
        return item.supporting_excerpt
    start = max(0, item.excerpt_start - CONTEXT_WINDOW)
    return page.text[start : item.excerpt_start + len(item.supporting_excerpt) + CONTEXT_WINDOW]


def surrounding_text(bundle: Bundle, item: Evidence) -> str:
    return bundle.contexts.get(item.id, item.supporting_excerpt)


def finding_signature(bundle: Bundle, finding: Finding) -> tuple[Any, ...]:
    """What a finding rests on: its claim, verdict and the exact source passages cited."""
    by_id = {item.id: item for item in bundle.evidence}
    cited = sorted(
        (by_id[ref].source_url, by_id[ref].excerpt_start or 0)
        for ref in finding.evidence_ids
        if ref in by_id
    )
    return (finding.claim, finding.verdict, tuple(cited))
