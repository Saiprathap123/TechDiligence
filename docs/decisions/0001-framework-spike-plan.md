# ADR 0001: LangGraph decision and integration validation plan

Date: 2026-12-04
Status: framework and core stack accepted by the user; implementation and integration validation pending.

## Context

The assessment needs one researcher, explicit workflow state, verification and bounded gap-resolution loops, persisted human review, evidence records, budgets, permissions, and observable execution. The user has confirmed LangGraph for orchestration, FastAPI for the backend, Next.js for the frontend, PostgreSQL for product/audit records, and Langfuse for observability. OpenTelemetry remains the instrumentation standard from the original brief.

## Decision

Use LangGraph as the sole orchestration framework. Use plain Python and provider SDKs for model calls and Pydantic for contracts. Do not add a direct LangChain agent/integration layer or implement an Agno comparison. Inspect required transitive dependencies separately; excluding a LangChain application layer does not promise no LangChain-related package appears in the dependency tree.

LangGraph controls transitions. The thin harness enforces routing, permissions, budgets, timeout/retry accounting, validation, and trace context on model/tool calls inside graph steps. PostgreSQL business evidence and audit records remain separate from checkpoint tables and exported observability data.

The choice follows the explicit state-machine design and the user's direction; no measured superiority over alternatives is claimed. The original framework comparison was narrowed to LangGraph validation and has now been removed from active scope.

References: [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview), [persistence](https://docs.langchain.com/oss/python/langgraph/persistence), [interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts).

## Integration validation plan

Timebox to one engineering day after implementation approval. Agree the paid-call allowance and exact environment before starting. Use one real HTTP fetch and one approved read-only MCP tool, selected provider/model settings, versioned prompts, Pydantic schemas, PostgreSQL checkpointing, and redacted Langfuse/OpenTelemetry traces.

The user now prefers official free quotas/legitimate credits, with zero new cash spending by default. Bound calls/tokens and use public/synthetic non-sensitive fixtures. Insufficient free quota leaves live checks incomplete rather than enabling paid usage. GitHub Actions will replay deterministic controls; trusted real-model evals remain required for prompt quality.

Workflow contract:

```text
Confirm requirements -> Research -> Verify -> Detect gaps
                                ^                |
                                |-- bounded -----|
Sufficient evidence -> Compare -> Human review -> Finalize
```

If research cannot resolve a gap within limits, preserve unknown/conflicting findings and expose the limitation. Do not loop until a preferred verdict appears. The acceptance/review gate remains mandatory.

1. Define typed graph state and explicit requirement/research/verification/gap/comparison/review transitions.
2. Connect PostgreSQL checkpointing; separate replay-safe deterministic work from external effects.
3. Invoke shared policy wrappers for HTTP, MCP, and model calls. Persist routing decisions and reserve costs before calls.
4. Trigger execution from a minimal FastAPI entry point with authorized run ownership; durable dispatch ownership remains explicit.
5. Pause at review, terminate the worker, restart, and resume only with an authorized decision for the correct revision.
6. Capture correlated, redacted Langfuse/OpenTelemetry traces and structured results.

## Tests and measurements

- Supported claims retain valid evidence references and matching excerpts.
- Insufficient, stale, or blocked support becomes unknown; conflicts retain both sources.
- Gap re-research is bounded by steps, retries, time, tokens, and cost.
- Denied tools and prompt injection cannot expand permissions or alter requirements.
- Timeouts, rate limits, invalid outputs, and defined fallbacks have visible bounded attempts.
- Budget exhaustion prevents the next paid call; reservations reconcile across failures and concurrent dispatch.
- Crash/restart and duplicate delivery do not duplicate persisted effects or trigger uncontrolled repeated spending.
- Review state survives restart; unauthorized or wrong-revision approval fails.
- Cancellation stops subsequent dispatch and produces visible terminal state.
- Traces correlate routing, research, tools, verification, retries, cost, and review without exposing secrets.

Use at least three repeats per selected core fixture if the approved time/cost allowance permits. Record dependency/model/prompt versions, source hashes, schema validity, label-based claim support, wall-clock time, tokens, paid cost, trace completeness, implementation effort, and all incomplete checks. Separate frozen replay from live integration; do not promise deterministic model answers.

## Acceptance and consequences

Hard gates: persisted restart/resume, enforceable budgets and permissions, valid structured output, bounded visible errors/retries, real MCP integration, authorized human review, and correlated redacted traces. Resolve failed gates before dependent implementation; do not change frameworks silently or expand spending to force a pass.

Deliver an isolated LangGraph integration spike, shared fixtures, trace samples, results/limits, and a dated validation record. Keep this ADR as the decision and experiment plan. Any later framework replacement requires explicit review and a superseding ADR. The thin harness remains execution policy rather than a second workflow engine.

## Change history

- 2026-12-04: Replaced the original equal-time LangGraph–Agno selection experiment with LangGraph-primary validation and a smaller Agno complexity comparison, as directed by the user. Kept all reliability gates and explicit implementation approval.


- 2026-12-04: User fixed LangGraph, Langfuse, PostgreSQL, FastAPI, and Next.js. Removed Agno comparison and direct LangChain application-layer plans; retained chosen-stack validation.

- 2026-12-04: Added confirmed free-credit and CI/CD direction, personal non-commercial demo scope, proposed service choices, and documented hosted-worker limits.
