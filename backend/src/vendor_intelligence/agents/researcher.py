"""Tool-using researcher agent: a LangGraph loop (model -> tools -> model) per candidate.

The agent chooses what to search, which pages to read and what to record. Code owns the
contracts: it only fetches same-host URLs, only lets findings cite passages the agent has
actually been shown, keeps every request small by rebuilding the context from a compact
ledger, and guarantees the loop can stop.
"""

import json
import re
from dataclasses import dataclass, field
from typing import Any, Literal, TypedDict
from urllib.parse import urlsplit
from uuid import uuid4

from langgraph.config import get_config, get_stream_writer
from langgraph.graph import END, START, StateGraph
from langgraph.managed.is_last_step import RemainingSteps
from langgraph.runtime import Runtime
from pydantic import ValidationError

from vendor_intelligence.domain.contracts import (
    Candidate,
    DraftFinding,
    Quotation,
    Requirement,
)
from vendor_intelligence.domain.pricing import PricePlan
from vendor_intelligence.domain.questions import MAX_OPTIONS, Option, Question, normalise
from vendor_intelligence.limits import LIMITS
from vendor_intelligence.observability.tracing import trace_step
from vendor_intelligence.tools.fetch import Page

PASSAGE_CHARACTERS = 480
RECENT_TURNS = 3
VERDICTS = ("met", "unmet", "unknown", "conflicting")
STOPWORDS = {"the", "a", "an", "of", "to", "and", "or", "for", "in", "on", "is", "are", "with"}


def _tool(
    name: str, description: str, properties: dict[str, Any], required: list[str]
) -> dict[str, Any]:
    return {
        "type": "function",
        "function": {
            "name": name,
            "description": description,
            "parameters": {
                "type": "object",
                "properties": properties,
                "required": required,
                "additionalProperties": False,
            },
        },
    }


TOOLS = [
    _tool(
        "search_web",
        "Search the vendor's verified official sources. Returns candidate URLs only.",
        {"queries": {"type": "array", "items": {"type": "string"}}},
        ["queries"],
    ),
    _tool(
        "fetch_pages",
        "Load pages into your workspace. Use URLs from search_web or the same website. "
        "Returns page ids and sizes, not the text; read passages next.",
        {"urls": {"type": "array", "items": {"type": "string"}}},
        ["urls"],
    ),
    _tool(
        "find_in_page",
        "Keyword-search one loaded page. Returns the best matching passages with ids.",
        {
            "page_id": {"type": "string"},
            "queries": {"type": "array", "items": {"type": "string"}},
        },
        ["page_id", "queries"],
    ),
    _tool(
        "read_passages",
        "Read consecutive passages of a loaded page, starting at passage number `start`.",
        {
            "page_id": {"type": "string"},
            "start": {"type": "integer", "minimum": 0},
            "count": {"type": "integer", "minimum": 1},
        },
        ["page_id", "start", "count"],
    ),
    _tool(
        "record_finding",
        "Record or replace your finding for one requirement. Cite only passage ids you "
        "were shown. met/unmet need at least one passage; conflicting needs passages from "
        "two different pages that disagree.",
        {
            "requirement_id": {"type": "string"},
            "claim": {"type": "string", "description": "One factual sentence, under 300 chars."},
            "verdict": {"type": "string", "enum": list(VERDICTS)},
            "passage_ids": {"type": "array", "items": {"type": "string"}},
        },
        ["requirement_id", "claim", "verdict", "passage_ids"],
    ),
    _tool(
        "record_price_plan",
        "Record one published pricing plan for the cost requirement. Copy numbers exactly "
        "from passages you were shown; never calculate. The application computes the cost.",
        {
            "name": {"type": "string"},
            "base_price_usd": {"type": "number"},
            "base_period": {"type": "string", "enum": ["month", "year"]},
            "per_seat_usd": {"type": "number"},
            "per_seat_period": {"type": "string", "enum": ["month", "year"]},
            "seats_included": {"type": "integer"},
            "included_units": {"type": "number", "description": "Units included per month."},
            "driver": {
                "type": "string",
                "description": "Name of the buyer usage quantity this plan meters.",
            },
            "driver_is_lower_bound": {
                "type": "boolean",
                "description": "True if the vendor's billable unit counts more than the driver.",
            },
            "overage_usd": {"type": "number"},
            "overage_per_units": {
                "type": "number",
                "description": "Units covered by one overage price (for example 100000).",
            },
            "max_units": {"type": "number", "description": "Hard monthly limit of the plan."},
            "custom_quote": {"type": "boolean", "description": "Priced only by contacting sales."},
            "free_self_hosted": {
                "type": "boolean",
                "description": "Free software you run yourself.",
            },
            "other_charges": {
                "type": "array",
                "items": {"type": "string"},
                "description": "Other fees the page lists for this plan that the fields above "
                "cannot total, each copied as written (for example a charge per SSO user). "
                "The plan is then priced as a minimum.",
            },
            "passage_ids": {"type": "array", "items": {"type": "string"}},
        },
        ["name", "passage_ids"],
    ),
    _tool(
        "finish",
        "End the research. Requirements without a recorded finding become unknown.",
        {"summary": {"type": "string"}},
        [],
    ),
]

ASK_TOOL = _tool(
    "ask_user",
    "Ask the buyer one question when their answer would change what you research or conclude "
    "and neither the buyer context nor the official sources can settle it: which edition or "
    "deployment they mean, which company is the right vendor, a volume or seat count the "
    "pricing needs. The buyer answers after you finish; do not wait. Keep working on every "
    "other requirement, record what depends on the answer as unknown, then finish. Never ask "
    "what the sources or buyer context already answer, and never ask for evidence about the "
    "vendor: the buyer's answer is scope, not proof.",
    {
        "question": {"type": "string", "description": "One short, specific question."},
        "why": {"type": "string", "description": "Why the answer changes the research."},
        "kind": {
            "type": "string",
            "enum": ["scope", "identity", "cost"],
            "description": "scope: edition/deployment/region; identity: which vendor or "
            "product; cost: a volume, seats or usage number for pricing.",
        },
        "options": {
            "type": "array",
            "items": {"type": "string"},
            "maxItems": MAX_OPTIONS,
            "description": "Likely answers, each a short label. Leave empty for a free answer.",
        },
        "requirement_ids": {
            "type": "array",
            "items": {"type": "string"},
            "description": "The requirements that depend on the answer.",
        },
        "if_skipped": {
            "type": "string",
            "description": "What you will do if the buyer does not answer.",
        },
    },
    ["question", "why", "kind"],
)


@dataclass
class PassageStore:
    """Full page text lives only here, in working memory; models see numbered passages."""

    pages: dict[str, Page] = field(default_factory=dict)
    by_url: dict[str, str] = field(default_factory=dict)
    seen: set[str] = field(default_factory=set)

    def add(self, page: Page) -> str:
        # Collapse whitespace runs so no passage is blank; offsets refer to this text.
        page.text = " ".join(page.text.split())
        page_id = f"p{len(self.pages) + 1}"
        self.pages[page_id] = page
        self.by_url[page.url] = page_id
        return page_id

    def count(self, page_id: str) -> int:
        page = self.pages[page_id]
        return -(-len(page.text) // PASSAGE_CHARACTERS)

    def passage(self, passage_id: str) -> tuple[Page, str, int] | None:
        match = re.fullmatch(r"(p\d+):(\d+)", passage_id)
        if not match or match[1] not in self.pages:
            return None
        page, index = self.pages[match[1]], int(match[2])
        offset = index * PASSAGE_CHARACTERS
        if offset >= len(page.text):
            return None
        return page, page.text[offset : offset + PASSAGE_CHARACTERS], offset

    def show(self, page_id: str, index: int) -> dict[str, str]:
        passage_id = f"{page_id}:{index}"
        found = self.passage(passage_id)
        assert found is not None
        self.seen.add(passage_id)
        return {"passage_id": passage_id, "text": found[1]}

    def read(self, page_id: str, start: int, count: int) -> list[dict[str, str]]:
        last = min(self.count(page_id), start + count)
        return [self.show(page_id, index) for index in range(max(0, start), last)]

    def find(self, page_id: str, queries: list[str], limit: int = 20) -> list[dict[str, str]]:
        page = self.pages[page_id]
        phrases = [q.casefold().strip() for q in queries if q.strip()]
        terms = {
            word
            for phrase in phrases
            for word in re.findall(r"[a-z0-9]+", phrase)
            if len(word) > 1 and word not in STOPWORDS
        }
        scored: list[tuple[int, int]] = []
        for index in range(self.count(page_id)):
            start = index * PASSAGE_CHARACTERS
            text = page.text[start : start + PASSAGE_CHARACTERS].casefold()
            score = sum(1 for word in terms if word in text)
            score += 2 * sum(1 for phrase in phrases if phrase in text)
            if score:
                scored.append((-score, index))
        return [self.show(page_id, index) for _, index in sorted(scored)[:limit]]


@dataclass
class Workspace:
    store: PassageStore = field(default_factory=PassageStore)
    ledger: dict[str, dict[str, Any]] = field(default_factory=dict)
    plans: dict[str, PricePlan] = field(default_factory=dict)
    notes: list[str] = field(default_factory=list)
    touched: set[str] = field(default_factory=set)  # requirements recorded this round
    progress: list[str] = field(default_factory=list)
    turns: list[dict[str, Any]] = field(default_factory=list)
    limitations: list[str] = field(default_factory=list)
    known_hosts: set[str] = field(default_factory=set)
    questions: list[Question] = field(default_factory=list)


class AgentState(TypedDict, total=False):
    candidate: Candidate
    requirements: list[Requirement]
    workspace: Workspace
    steps: int
    idle: int
    malformed: int
    failures: int
    repeats: int
    signature: str
    status: Literal["running", "finished", "stopped"]
    stop_reason: str
    retry: bool
    context: list[str]
    usage_lines: list[str]
    drivers: list[str]
    remaining_steps: RemainingSteps
    focus: dict[str, str]
    round: int
    finish_warned: bool
    computed_requirement_id: str | None
    github_orgs: list[str]


def as_list(value: Any) -> list[str]:
    """Models sometimes send one string where a list is expected; never split it into
    characters."""
    if isinstance(value, str):
        return [value] if value.strip() else []
    if isinstance(value, list):
        return [str(item) for item in value if str(item).strip()]
    return []


def _host(url: str) -> str | None:
    try:
        return urlsplit(url).hostname
    except ValueError:
        return None


def safe_reason(error: Exception) -> str:
    """Our own validation messages may be shown; anything else shows only its class."""
    if isinstance(error, ValueError | TimeoutError):
        return str(error)[:120] or type(error).__name__
    return type(error).__name__


def render_task(state: AgentState) -> str:
    """Rebuild the whole working context each step so a request stays small."""
    ws, candidate = state["workspace"], state["candidate"]
    lines = [
        f"STEP {state.get('steps', 0)}",
        f"Candidate: {candidate.name} (vendor_id {candidate.id}; published by "
        f"{candidate.vendor}). Suggested search: {candidate.query}",
        "Requirements to research for this candidate only:",
    ]
    for item in state["requirements"]:
        extra = (
            f" [buyer context: {item.source_text}]"
            if item.source_text and item.source_text != item.text
            else ""
        )
        lines.append(f"- {item.id} ({item.kind}): {item.text}{extra}")
    if state.get("context"):
        lines.append("Buyer context (background for fit and pricing, NOT requirements):")
        lines.extend(f"- {note}" for note in state["context"])
    if state.get("usage_lines"):
        lines.append("Buyer usage per month, computed by code from the buyer's own numbers:")
        lines.extend(f"- {note}" for note in state["usage_lines"])
    if state.get("github_orgs"):
        lines.append(
            "Verified GitHub organization(s) of this vendor: "
            + ", ".join(state["github_orgs"])
            + ". Only repositories they own count as the vendor's own."
        )
    if state.get("focus"):
        lines.append(
            f"Unresolved focus (follow-up round {state.get('round', 1)}): verification could "
            "not confirm these requirements. Work ONLY on them. Try a different angle than "
            "before: do not repeat earlier searches or re-read pages already read. Re-record "
            "each one; unknown is valid if the official sources truly do not say:"
        )
        lines.extend(f"- {rid}: {hint}" for rid, hint in state["focus"].items())
    loaded = [
        f"{page_id} {page.url} ({ws.store.count(page_id)} passages)"
        for page_id, page in ws.store.pages.items()
    ]
    lines.append("Pages loaded: " + ("; ".join(loaded) if loaded else "none"))
    recorded = {
        rid: f"{rec['verdict']}: {rec['claim']} [{', '.join(rec['passage_ids'])}]"
        for rid, rec in ws.ledger.items()
    }
    lines.append("LEDGER " + json.dumps(recorded, ensure_ascii=False))
    missing = [item.id for item in state["requirements"] if item.id not in ws.ledger]
    lines.append("Not yet recorded: " + (", ".join(missing) if missing else "none"))
    if ws.progress:
        lines.append("Earlier steps (oldest first):")
        lines.extend(ws.progress)
    lines.append("Call the next tool.")
    return "\n".join(lines)


def build_messages(state: AgentState) -> list[dict[str, Any]]:
    ws = state["workspace"]
    messages: list[dict[str, Any]] = [{"role": "user", "content": render_task(state)}]
    for turn in ws.turns[-RECENT_TURNS:]:
        messages.append(turn["assistant"])
        messages.extend(turn["tools"])
    return messages


async def reason(state: AgentState, runtime: Runtime[Any]) -> dict[str, Any]:
    from vendor_intelligence.graph.state import failure_reason
    from vendor_intelligence.providers.errors import BAD_REQUEST_ERRORS

    ws, candidate = state["workspace"], state["candidate"]
    steps = state.get("steps", 0)
    # LangGraph's own step budget: stop gracefully before it raises GraphRecursionError.
    if state.get("remaining_steps", 99) <= 2:
        ws.limitations.append(f"{candidate.name}: research reached its step guard.")
        return {"status": "stopped", "stop_reason": "step guard"}
    try:
        tools = [*TOOLS, ASK_TOOL] if runtime.context.can_ask else list(TOOLS)
        discover = getattr(runtime.context.sources, "mcp_tools", None)
        if callable(discover):
            tools.extend(await discover())
        message = await runtime.context.agent_call(build_messages(state), tools)
    except BAD_REQUEST_ERRORS:
        # The provider could not parse the model's tool call; let it try again, a few times.
        malformed = state.get("malformed", 0) + 1
        ws.progress.append("A previous tool call was malformed; call a tool with valid arguments.")
        if malformed >= 4:
            ws.limitations.append(f"{candidate.name}: research stopped (repeated malformed calls).")
            return {"status": "stopped", "stop_reason": "malformed", "malformed": malformed}
        return {"malformed": malformed, "steps": steps + 1, "retry": True}
    except Exception as error:
        reason_text = failure_reason(error)
        ws.limitations.append(f"{candidate.name}: research stopped. {reason_text}")
        return {"status": "stopped", "stop_reason": reason_text}
    ws.turns.append({"assistant": message, "tools": []})
    return {"steps": steps + 1, "retry": False}


def after_reason(state: AgentState) -> str:
    if state.get("status") == "stopped":
        return END
    return "reason" if state.get("retry") else "act"


async def run_tool(
    name: str, args: dict[str, Any], state: AgentState, runtime: Runtime[Any]
) -> tuple[dict[str, Any], str]:
    """Execute one tool. Returns (result for the model, one-line progress note)."""
    ws, candidate = state["workspace"], state["candidate"]
    sources = runtime.context.sources
    store = ws.store

    if name == "search_web":
        queries = [q[:300] for q in as_list(args.get("queries"))]
        results: list[dict[str, Any]] = []
        for query in queries:
            try:
                urls = await sources.search(query, candidate.vendor)
            except Exception as error:
                results.append({"query": query, "error": safe_reason(error)})
                note = f"{candidate.name}: search failed ({safe_reason(error)})"
                if note not in ws.limitations:
                    ws.limitations.append(note)
                continue
            for url in urls:
                if host := _host(url):
                    ws.known_hosts.add(host)
            results.append(
                {
                    "query": query,
                    "urls": [{"url": url, "loaded_as": store.by_url.get(url)} for url in urls],
                }
            )
        count = sum(len(r.get("urls", [])) for r in results)
        return {"results": results}, f"search_web {queries} -> {count} URLs"

    if name == "fetch_pages":
        urls = as_list(args.get("urls"))
        loaded: list[dict[str, Any]] = []
        notes: list[str] = []
        for url in urls:
            if url in store.by_url:
                loaded.append({"url": url, "page_id": store.by_url[url], "note": "already loaded"})
                continue
            if _host(url) not in ws.known_hosts:
                loaded.append({"url": url, "error": "Only URLs on hosts returned by search_web"})
                continue
            try:
                page = await sources.fetch(url, candidate.vendor)
            except Exception as error:
                reason_text = safe_reason(error)
                ws.limitations.append(f"{candidate.name}: {url} was not used ({reason_text}).")
                loaded.append({"url": url, "error": reason_text})
                notes.append(f"failed {url}")
                continue
            if getattr(page, "truncated", False):
                ws.limitations.append(
                    f"{candidate.name}: {page.url} is very large; only its first part was read."
                )
            page_id = store.add(page)
            store.by_url[url] = page_id
            if host := _host(page.url):
                ws.known_hosts.add(host)
            loaded.append(
                {
                    "url": url,
                    "page_id": page_id,
                    "passages": store.count(page_id),
                    "opening": page.text[:160],
                }
            )
            notes.append(f"{page_id}={url}")
        return {"pages": loaded}, "fetch_pages -> " + ("; ".join(notes) or "nothing new")

    if name in ("find_in_page", "read_passages"):
        page_id = str(args.get("page_id", ""))
        if page_id not in store.pages:
            return {"error": f"Unknown page_id {page_id!r}"}, f"{name} unknown page"
        if name == "find_in_page":
            queries = as_list(args.get("queries"))
            found = store.find(page_id, queries)
            ids = ",".join(item["passage_id"] for item in found) or "no matches"
            return {"passages": found}, f"find_in_page {page_id} {queries} -> {ids}"
        start, count = int(args.get("start", 0)), max(int(args.get("count", 3)), 1)
        read = store.read(page_id, start, count)
        return {"passages": read}, f"read_passages {page_id} from {start} -> {len(read)} passages"

    if name == "record_price_plan":
        passage_ids = as_list(args.get("passage_ids"))
        unseen = [p for p in passage_ids if p not in store.seen]
        if not passage_ids or unseen:
            return (
                {"error": "Cite the passages you were shown that state this plan's prices."},
                "record_price_plan rejected",
            )
        try:
            plan = PricePlan.model_validate({**args, "passage_ids": passage_ids})
        except ValidationError:
            return {"error": "Invalid plan: check field types and non-negative numbers."}, (
                "record_price_plan rejected"
            )
        if plan.driver and plan.driver not in state.get("drivers", []):
            return (
                {"error": f"driver must be one of {state.get('drivers', [])} or omitted."},
                "record_price_plan rejected",
            )
        ws.plans[plan.name] = plan
        return {"recorded_plan": plan.name}, f"record_price_plan {plan.name}"

    if name == "record_finding":
        rid = str(args.get("requirement_id", ""))
        if rid not in {item.id for item in state["requirements"]}:
            return {"error": f"Unknown requirement_id {rid!r}"}, "record_finding rejected"
        passage_ids = as_list(args.get("passage_ids"))
        unseen = [p for p in passage_ids if p not in store.seen]
        if unseen:
            return (
                {"error": f"You have not been shown passages {unseen}; read them first."},
                f"record_finding {rid} rejected",
            )
        try:
            draft = DraftFinding(
                requirement_id=rid,
                claim=str(args.get("claim", "")),
                verdict=args.get("verdict", ""),
                quotes=[Quotation(passage_id=p) for p in passage_ids],
            )
        except ValidationError:
            return (
                {
                    "error": "Invalid finding: claim 1-350 characters, verdict one of "
                    f"{list(VERDICTS)}, at most 4 passages."
                },
                f"record_finding {rid} rejected",
            )
        pages_cited = {pid.split(":")[0] for pid in passage_ids}
        if draft.verdict in ("met", "unmet") and not passage_ids:
            return {"error": "met/unmet need at least one cited passage."}, f"{rid} rejected"
        if draft.verdict == "conflicting" and len(pages_cited) < 2:
            return (
                {"error": "conflicting needs passages from two different pages."},
                f"record_finding {rid} rejected",
            )
        ws.ledger[rid] = {
            "claim": draft.claim,
            "verdict": draft.verdict,
            "passage_ids": passage_ids,
        }
        ws.touched.add(rid)
        return {"recorded": rid}, f"record_finding {rid} {draft.verdict}"

    if name == "ask_user":
        return queue_question(args, state, runtime)

    handles = getattr(sources, "mcp_handles", None)
    if callable(handles) and handles(name):
        # A read-only tool of another app. Its result is a page, so findings cite its passages.
        page = await sources.mcp_page(name, args, candidate.vendor)
        if page.url in store.by_url:
            return {"page_id": store.by_url[page.url], "note": "already loaded"}, f"{name} (again)"
        page_id = store.add(page)
        return (
            {"page_id": page_id, "passages": store.count(page_id), "opening": page.text[:160]},
            f"{name} -> {page_id}={page.url}",
        )

    return {"error": f"Unknown tool {name!r}"}, f"unknown tool {name}"


def queue_question(
    args: dict[str, Any], state: AgentState, runtime: Runtime[Any]
) -> tuple[dict[str, Any], str]:
    """Keep the agent's question for the graph to put to the buyer. A tool loop cannot pause the
    run itself, so the question waits in the workspace until the researcher has finished."""
    ws, candidate = state["workspace"], state["candidate"]
    if not runtime.context.can_ask:
        return {"error": "The buyer cannot be asked in this run. Record unknown instead."}, (
            "ask_user unavailable"
        )
    text = str(args.get("question", "")).strip()[:400]
    if not text:
        return {"error": "A question is required"}, "ask_user without a question"
    if any(normalise(item.question) == normalise(text) for item in ws.questions):
        return {"ok": True, "note": "You already asked this."}, "ask_user (already asked)"
    if len(ws.questions) >= LIMITS.max_questions_per_candidate:
        return {"error": "You have asked enough. Record unknown for the rest."}, (
            "ask_user refused: limit reached"
        )
    given = str(args.get("kind"))
    kind: Literal["scope", "identity", "cost"] = (
        "identity" if given == "identity" else "cost" if given == "cost" else "scope"
    )
    labels = [item.strip()[:80] for item in as_list(args.get("options")) if item.strip()]
    skip = str(args.get("if_skipped", "")).strip()[:300]
    ws.questions.append(
        Question(
            id=f"{candidate.id}-q{len(ws.questions) + 1}-{uuid4().hex[:6]}",
            kind=kind,
            header={"scope": "Scope", "identity": "Vendor", "cost": "Usage"}[kind],
            question=text,
            why=str(args.get("why", "")).strip()[:400],
            options=[Option(label=item) for item in dict.fromkeys(labels)][:MAX_OPTIONS],
            skip_effect=skip
            or "The research continues without this answer; what depends on it stays unknown.",
            candidate_id=candidate.id,
            requirement_ids=as_list(args.get("requirement_ids")),
        )
    )
    return (
        {
            "ok": True,
            "note": "Saved. The buyer answers after you finish. Do not wait: record what the "
            "sources say, mark what depends on the answer as unknown, then finish.",
        },
        f"ask_user: {text[:80]}",
    )


async def act(state: AgentState, runtime: Runtime[Any]) -> dict[str, Any]:
    ws, candidate = state["workspace"], state["candidate"]
    writer = get_stream_writer()
    turn = ws.turns[-1]
    calls = turn["assistant"].get("tool_calls") or []
    if not calls:
        idle = state.get("idle", 0) + 1
        ws.progress.append("No tool was called. Call a tool, or call finish when done.")
        if idle >= 2:
            ws.limitations.append(f"{candidate.name}: the agent stopped without finishing.")
            return {"status": "stopped", "stop_reason": "idle", "idle": idle}
        return {"idle": idle}
    update: dict[str, Any] = {"idle": 0}
    signature = state.get("signature", "")
    repeats = state.get("repeats", 0)
    failures = state.get("failures", 0)
    for call in calls:
        name = call["function"]["name"]
        args: Any = {}
        result: dict[str, Any]
        try:
            args = json.loads(call["function"]["arguments"] or "{}")
            if not isinstance(args, dict):
                raise ValueError
        except ValueError:
            args = {}
            result, note = {"error": "Arguments must be a JSON object"}, f"{name} bad arguments"
        else:
            if name == "finish":
                if state.get("focus"):
                    unrecorded = [rid for rid in state["focus"] if rid not in ws.touched]
                else:
                    unrecorded = [
                        item.id
                        for item in state["requirements"]
                        if item.id not in ws.ledger
                        and item.id != state.get("computed_requirement_id")
                    ]
                if unrecorded and not state.get("finish_warned"):
                    # Ending early is allowed, but only knowingly: say what is missing once.
                    result = {
                        "error": f"No finding is recorded for {unrecorded}. Record each one "
                        "(unknown is a valid verdict) or call finish again to end anyway."
                    }
                    note = f"finish refused: {unrecorded} not recorded"
                    update["finish_warned"] = True
                else:
                    result, note = {"ok": True}, "finish"
                    update["status"] = "finished"
            else:
                try:
                    with trace_step(
                        runtime.context.owner, f"tool.{name}", "", kind="tool"
                    ) as trace:
                        trace.input = args
                        result, note = await run_tool(name, args, state, runtime)
                        trace.output = result
                except Exception as error:  # a tool bug must not kill the agent's run
                    result, note = {"error": safe_reason(error)}, f"{name} failed"
        current = name + json.dumps(args, sort_keys=True)
        repeats = repeats + 1 if current == signature else 0
        signature = current
        failures = failures + 1 if "error" in result else 0
        turn["tools"].append(
            {
                "role": "tool",
                "tool_call_id": call["id"],
                "name": name,
                "content": json.dumps(result, ensure_ascii=False),
            }
        )
        ws.progress.append(f"{state.get('steps', 0)}. {note}")
        writer({"type": "stage", "message": f"Researching {candidate.name}: {note}"[:200]})
    update.update(signature=signature, repeats=repeats, failures=failures)
    if update.get("status") != "finished":
        if repeats >= 3:
            ws.limitations.append(f"{candidate.name}: the agent repeated the same call.")
            update.update(status="stopped", stop_reason="repeating")
        elif failures >= 6:
            ws.limitations.append(f"{candidate.name}: too many consecutive tool errors.")
            update.update(status="stopped", stop_reason="errors")
    return update


def after_act(state: AgentState) -> str:
    return END if state.get("status") in ("finished", "stopped") else "reason"


def agent_config() -> dict[str, Any]:
    """The parent's run config with a recursion limit sized to the step guard: each agent
    step is two supersteps (reason, act)."""
    return {**get_config(), "recursion_limit": 2 * LIMITS.agent_max_steps + 4}


def build_researcher_graph(context_schema: type) -> Any:
    """The tool loop of one researcher. Compiled stateless (`checkpointer=False`): it can run
    80 steps and its workspace grows with every one, so saving each step would write a lot of
    bytes and keep fetched page text. A finished candidate is saved by the graph that runs it;
    a candidate that was mid-loop when the process died starts again."""
    builder = StateGraph(AgentState, context_schema=context_schema)
    builder.add_node("reason", reason)
    builder.add_node("act", act)
    builder.add_edge(START, "reason")
    builder.add_conditional_edges("reason", after_reason, ["act", "reason", END])
    builder.add_conditional_edges("act", after_act, ["reason", END])
    return builder.compile(checkpointer=False)
