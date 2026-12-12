"""Where a run stops to ask the person, and what it does with the answer.

Three places can pause the run: after the lead's plan (the lead chose vendors the buyer did not
name), after verification (a researcher asked something only the buyer can answer) and before a
follow-up round once the run has spent real money. Each puts its questions to the person with
LangGraph's `interrupt` and carries on from the answer; the answer is context, never evidence.
"""

import re
from typing import Any

from langgraph.runtime import Runtime
from langgraph.types import Command, Send, interrupt

from vendor_intelligence.agents.lead import candidate_from_name, extract_scenario
from vendor_intelligence.domain.contracts import Candidate
from vendor_intelligence.domain.intake import IntakeState
from vendor_intelligence.domain.pricing import UsageScenario
from vendor_intelligence.domain.questions import (
    Answer,
    Option,
    Question,
    check_answers,
    describe,
    normalise,
    parse_answers,
)
from vendor_intelligence.graph.routing import after_verify
from vendor_intelligence.graph.state import ResearchContext, ResearchState, stage
from vendor_intelligence.limits import LIMITS

RESEARCH_FURTHER = "Research further"
ACCEPT_UNKNOWN = "Accept as unknown"
PLAN_TRIES = 3


def pause(questions: list[Question]) -> dict[str, Any]:
    """Stop the run until the person answers. The call returns their answers on resume."""
    stage("Waiting for your answer")
    value = interrupt({"questions": [item.model_dump(mode="json") for item in questions]})
    answers = parse_answers(value)
    check_answers(questions, answers)
    return {item.id: answers.get(item.id, Answer(skipped=True)) for item in questions}


def lead_chose_candidates(candidates: list[Candidate], intake: IntakeState) -> bool:
    """Whether any candidate is one the buyer did not name. Only the buyer's own words count."""
    said = " ".join(
        [
            *(
                f"{item.topic} {item.understanding} {item.source_quote}"
                for item in intake.brief.items
            ),
            *intake.brief.named_options,
        ]
    ).casefold()
    return any(
        item.name.casefold() not in said and item.vendor.casefold() not in said
        for item in candidates
    )


def names_in(text: str) -> list[str]:
    return list(dict.fromkeys(item.strip() for item in re.split(r"[,;\n]", text) if item.strip()))


async def confirm_plan(state: ResearchState, runtime: Runtime[ResearchContext]) -> dict[str, Any]:
    """Let the buyer approve or change the lead's candidates before any research is spent on
    them. Asked only when the lead chose a vendor the buyer did not name."""
    plan, intake = state["plan"], state["intake"]
    if not runtime.context.can_ask:
        return {}
    update: dict[str, Any] = {}
    waiting: list[Question] = []
    if lead_chose_candidates(plan.candidates, intake):
        waiting.append(plan_question(plan.candidates))
    if needs_usage(state.get("scenario")):
        waiting.append(USAGE_QUESTION)
    if not waiting:
        return {}
    answers = pause(waiting)
    if USAGE_QUESTION in waiting:
        update.update(await usage_update(state, runtime, answers["usage"]))
    if "plan" not in answers:
        return update
    return {**update, **await settle_plan(state, answers["plan"])}


USAGE_QUESTION = Question(
    id="usage",
    kind="cost",
    header="Usage",
    question="What usage should I price? For example monthly active users, requests per month "
    "or seats.",
    why="Most vendors price by usage, so a monthly total needs your numbers. Without them each "
    "plan shows its published price only.",
    skip_effect="Prices are shown per plan, without a total for your usage.",
)


def needs_usage(scenario: UsageScenario | None) -> bool:
    return scenario is None or (not scenario.quantities and scenario.seats is None)


async def usage_update(
    state: ResearchState, runtime: Runtime[ResearchContext], answer: Answer
) -> dict[str, Any]:
    """The buyer's own words about their usage, read into numbers the same way as the brief's."""
    if answer.empty:
        return {"notes": [f"The buyer skipped a question. {USAGE_QUESTION.skip_effect}"]}
    context = [
        *state.get("context", []),
        f"The buyer said (asked: {USAGE_QUESTION.question}): {describe(answer)}",
    ]
    scenario = await extract_scenario(runtime, state["requirements"], context)
    return {
        "context": context,
        "scenario": scenario or state.get("scenario"),
        "asked": [*state.get("asked", []), normalise(USAGE_QUESTION.question)],
    }


def plan_question(candidates: list[Candidate]) -> Question:
    return Question(
        id="plan",
        kind="plan",
        header="Candidates",
        question="I chose these candidates to compare. Which should I research?",
        why="You did not name all of them, and each one takes a full research pass. "
        "Untick any you do not want, or add your own.",
        options=[
            Option(label=item.name, description="" if item.vendor == item.name else item.vendor)
            for item in candidates
        ],
        multiple=True,
        default=[item.name for item in candidates],
        skip_effect="All of them are researched.",
    )


async def settle_plan(state: ResearchState, answer: Answer) -> dict[str, Any]:
    """Apply the buyer's answer about the candidates. Fewer than two is not a comparison, so the
    run asks again, a few times, before leaving the list as the lead planned it."""
    plan = state["plan"]
    question = plan_question(plan.candidates)
    for attempt in range(PLAN_TRIES):
        if attempt:
            question = question.model_copy(
                update={"question": "Please keep at least two candidates to compare."}
            )
            answer = pause([question])["plan"]
        if answer.empty:
            return {}
        chosen = [item for item in plan.candidates if item.name in answer.selected]
        taken = {item.id for item in chosen} | {item.id for item in plan.candidates}
        added: list[Candidate] = []
        for name in names_in(answer.text):
            if name.casefold() in {item.name.casefold() for item in [*chosen, *added]}:
                continue
            added.append(candidate_from_name(name, taken | {item.id for item in added}))
        final = [*chosen, *added]
        if len(final) >= 2:
            note = "Buyer reviewed the candidates: " + ", ".join(item.name for item in final) + "."
            return {"plan": plan.model_copy(update={"candidates": final}), "notes": [note]}
    return {"notes": ["The candidate list was left as the lead planned it."]}


def pending_questions(state: ResearchState, runtime: Runtime[ResearchContext]) -> list[Question]:
    """New questions from the researchers, within the limits that keep a run from asking forever."""
    asked = set(state.get("asked", []))
    if not runtime.context.can_ask or state.get("ask_rounds", 0) >= LIMITS.max_ask_rounds:
        return []
    found: list[Question] = []
    for bundle in state.get("bundles", []):
        for item in bundle.questions:
            key = normalise(item.question)
            if key not in asked:
                asked.add(key)
                found.append(item)
    return found[: max(0, LIMITS.max_questions_per_run - len(state.get("asked", [])))]


def focus_for(
    question: Question, state: ResearchState, said: str, computed: str | None
) -> dict[str, str]:
    """The requirements a researcher should look at again now that its question is answered."""
    known = {item.id for item in state["requirements"]}
    targets = [item for item in question.requirement_ids if item in known and item != computed]
    if not targets:
        targets = [
            item.requirement_id
            for item in state.get("findings", [])
            if item.vendor_id == question.candidate_id
            and item.verdict in ("unknown", "conflicting")
            and item.requirement_id in known
            and item.requirement_id != computed
        ]
    hint = f"The buyer answered your question ({question.question}): {said}. Use it as scope."
    focus = {item: hint for item in targets}
    if question.kind == "cost" and computed:
        focus[computed] = (
            f"{hint} Record the price plans again, using the buyer usage now listed above."
        )
    return focus


async def ask(state: ResearchState, runtime: Runtime[ResearchContext]) -> Command[Any]:
    """After verification: put the researchers' questions to the buyer, then send a focused
    follow-up to each candidate whose question was answered. With nothing to ask, the run
    carries on as it would have."""
    questions = pending_questions(state, runtime)
    if not questions:
        return Command(goto=after_verify(state))
    answers = pause(questions)
    context = list(state.get("context", []))
    notes: list[str] = []
    answered: list[Question] = []
    for item in questions:
        answer = answers[item.id]
        if answer.empty:
            notes.append(f"The buyer skipped a question ({item.question}). {item.skip_effect}")
            continue
        context.append(f"The buyer said (asked: {item.question}): {describe(answer)}")
        answered.append(item)
    scenario = state.get("scenario")
    if any(item.kind == "cost" for item in answered):
        # The answer is the buyer's own words, so numbers in it count like any they wrote.
        scenario = await extract_scenario(runtime, state["requirements"], context) or scenario
    computed = state.get("computed_requirement_id")
    focus: dict[str, dict[str, str]] = {}
    for item in answered:
        if item.candidate_id:
            said = describe(answers[item.id])
            focus.setdefault(item.candidate_id, {}).update(focus_for(item, state, said, computed))
    candidates = {item.id: item for item in state["plan"].candidates}
    sends = [
        Send(
            "research",
            {
                "candidate": candidates[candidate_id],
                "requirements": state["requirements"],
                "context": context,
                "scenario": scenario,
                "computed_requirement_id": computed,
                # With no saved working notes (the process restarted while it waited), the
                # researcher starts over rather than replacing a full result with a partial one.
                "focus": hints if runtime.context.workspaces.get(candidate_id) else {},
                "round": max(state.get("round", 0), 1),
            },
        )
        for candidate_id, hints in focus.items()
        if candidate_id in candidates and (hints or candidate_id in runtime.context.workspaces)
    ]
    if sends:
        stage(f"Researching again with your answers: {len(sends)} candidate(s)")
    update = {
        "context": context,
        "scenario": scenario,
        "asked": [*state.get("asked", []), *(normalise(item.question) for item in questions)],
        "ask_rounds": state.get("ask_rounds", 0) + 1,
        "notes": notes,
    }
    return Command(update=update, goto=sends or after_verify(state))


async def approve_follow_up(
    state: ResearchState, runtime: Runtime[ResearchContext]
) -> dict[str, Any]:
    """Before another research round, once the run has spent real money, ask whether it is
    worth it. Declining keeps the unresolved requirements unknown; it never guesses."""
    follow_ups = state.get("follow_ups", [])
    context = runtime.context
    limit = LIMITS.follow_up_approval_usd
    if not (context.can_ask and follow_ups and limit >= 0 and context.cost_usd >= limit):
        return {}
    vendors = {item.vendor_id for item in follow_ups}
    question = Question(
        id=f"follow-up-{state.get('round', 1)}",
        kind="follow_up",
        header="More research",
        question=f"{len(follow_ups)} requirement(s) are still unknown after the first pass. "
        "Research them further?",
        why=f"This run has spent ${context.cost_usd:.2f} so far at list price. Another round "
        f"re-reads sources for {len(vendors)} candidate(s) and may still find nothing.",
        options=[
            Option(label=RESEARCH_FURTHER, description="Try a different search angle."),
            Option(label=ACCEPT_UNKNOWN, description="Keep them as unknown in the report."),
        ],
        skip_effect="No more research; these stay unknown.",
    )
    answer = pause([question])[question.id]
    if RESEARCH_FURTHER in answer.selected:
        return {}
    return {
        "follow_ups": [],
        # The review counted this round when it chose to dispatch it; nothing was dispatched.
        "round": max(state.get("round", 1) - 1, 0),
        "notes": ["The buyer chose not to research further; unresolved requirements stay unknown."],
    }
