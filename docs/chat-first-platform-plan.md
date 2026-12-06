# Chat-first agentic platform: product and delivery plan

Date: 2026-12-05
Status: current user direction; target design, not implemented functionality.
Supersedes the manual project/create/save/scope-first interaction in the original product plan.

## Product experience

The main interface is a conversation. A user describes a new application, an existing stack, or a technology decision in natural language. The agent extracts a working assessment, asks necessary clarifying questions, researches candidates, verifies findings, and produces an evidence-backed comparison. Scope is internal structured state, not a mandatory form or separate wizard.

Example input: “Compare Qdrant, Pinecone, Weaviate, and MongoDB Atlas for a RAG application with 10 million vectors. We need metadata filtering, hybrid search, and a Python SDK; managed deployment is preferred.” The agent distinguishes hard constraints from preferences, identifies missing workload/cost/deployment assumptions, and avoids claiming production capacity from vendor documentation alone.

No create-project form, explicit save action, or mandatory account step. Sign-in is optional. Signed-in conversations, assessments, and meaningful activity are recorded automatically. Existing demo work need not be carried into the new experience; do not add preservation UI or a migration workflow for it.

## Interface

- A chat composer and streamed assistant responses form the main workspace.
- A live activity panel shows actual stages and tool outcomes: interpreting requirements, awaiting clarification, researching a named candidate, reading a source, verifying a finding, retrying a failed source within budget, detecting a conflict, and preparing a comparison.
- An evidence panel exposes source URL/type/excerpt, retrieval/date metadata, verification, freshness, and uncertainty for each important finding.
- Results combine readable explanations with requirement/candidate matrices. Follow-up chat can refine constraints or request bounded additional investigation.
- Signed-in users get automatic conversation/assessment history. Anonymous users see a clear temporary-session notice.
- Stop/cancel, connection state, budget exhaustion, partial results, provider failure, and review/resume are real product states.

“Reasoning” in the interface means concise decision summaries, assumptions, evidence, and explanations of actions. Do not expose private model reasoning, hidden prompts, credentials, or raw internal graph state. Do not fabricate a thought stream or progress events. Stream assistant answer text where the provider supports it; stream stage/tool events from actual execution.

## Agent workflow

```text
User message
→ interpret intent and update typed assessment state
→ clarify only material gaps / show assumptions
→ plan bounded research
→ one researcher uses allowed tools
→ verify claim-to-evidence support
→ resolve gaps/conflicts within the same budget
→ compare and explain tradeoffs
→ human review and accepted assessment revision
```

LangGraph coordinates state transitions, pauses, and resumptions. Start with one researcher. Verification and routing are workflow steps, not justification for a team of agents. Model routing is deterministic configuration; provider SDKs handle model calls, Pydantic validates outputs, and the thin harness enforces tool permissions and execution limits. No direct LangChain agent layer.

## Runtime architecture

```text
Next.js chat UI
  ↕ same-origin API + server-sent event stream
FastAPI message/run/review endpoints
  → job dispatch / execution policy
Separate LangGraph worker
  → model router + official provider SDKs
  → read-only acquisition tools + external MCP
  → verifier + synthesizer

PostgreSQL: signed-in business state, run events, activity, evidence, review,
            budget/routing records, and separate graph checkpoint tables
Langfuse + OpenTelemetry: execution spans, model/tool usage, costs, latency, errors
Custom MCP server: authorized vendor/evidence services
```

Use SSE initially for server-to-browser progress and ordinary HTTP for sending messages, cancellation, and review. A durable worker owns long executions; closing an HTTP response must not accidentally restart or duplicate a signed-in run. PostgreSQL-backed dispatch/leases are the first broker candidate for the small pilot, subject to a recovery test. Add Redis or another broker only when operating requirements justify it.

Map LangGraph streaming into a stable, allowlisted public event schema. Events contain run ID, sequence, time, event type, and safe payload; server-side owner/session authorization governs access. Reconnect by cursor/event ID, replay already recorded signed-in events, and deduplicate client rendering. Reconnecting subscribes to the same run; it never starts another assessment. Never put bearer tokens in event-stream URLs.

## Guest and signed-in behavior

| Capability | Guest | Signed in |
|---|---|---|
| Chat and bounded assessment | Available | Available |
| Current-run progress and evidence | Available during active session | Available |
| Application activity/history in PostgreSQL | Not stored | Automatic |
| User-linked Langfuse export | Disabled | Enabled only with configured observability |
| Durable checkpoints and restart recovery | Not retained | Persisted and owner-scoped |
| Return to past conversations | Not retained | Automatic history |

Guest execution uses bounded transient session/run state, with no durable conversation, assessment, activity, or graph checkpoint records in PostgreSQL. Disconnect/timeout/restart limitations must be explicit; do not promise durable guest recovery. A signed, short-lived guest capability scopes its live stream and cancellation; arbitrary run IDs confer no access. Any proposal to retain guest state in a queue/cache needs an explicit TTL/privacy design before implementation.

Optional sign-in is a convenience for history and continuity, not a prerequisite for asking the agent. Signing in must preserve the active input. Do not retroactively upload anonymous conversation history without an explicit user action. Authentication/ownership checks remain mandatory for stored history and every signed-in run operation. Application no-retention behavior does not establish the separate model/search providers' retention policies.

## Activity versus observability

PostgreSQL is the source of truth for signed-in user activity: messages submitted, runs started/stopped, clarifications answered, evaluations completed/failed, findings reviewed, and recommendations accepted. Record actor, conversation/assessment/run IDs, event type, outcome, timestamp, and safe correlation identifiers. Do not collect keystrokes or duplicate all message/evidence content into audit details. Business writes and their required audit events commit atomically; use idempotent request IDs.

Langfuse/OTel explain execution: orchestration spans, routed model calls, token/cost accounting, retrieval/tool latency, verification, retries, fallback, and human-review pauses. Link by trace/run/assessment ID and pseudonymous user ID. PostgreSQL must keep working if telemetry export fails; report observability health separately. Do not send emails, credentials, raw private evidence, or unrestricted prompts to traces by default. Client-visible progress is a product event stream, not a direct exposure of Langfuse spans.

Full evaluation/review events are a target capability; they must not be generated before real execution exists. Live Langfuse receipt requires the user's private configuration and a verified export test.

## Production requirements

- Persist explicit run lifecycle and workflow/prompt/model versions. Enforce request idempotency, worker leases, checkpoint recovery, bounded retries, cancellation, and deterministic budget reservations before calls.
- Keep evidence provenance and four verdicts: met/unmet/unknown/conflicting. Preserve contradictory evidence. Missing evidence never proves absence. Human acceptance binds to a report/evidence revision.
- Apply network/SSRF controls, input/body limits, scoped tool permissions, and prompt-injection boundaries to all external content. MCP uses current spec/official SDK, server-specific tokens, and no credential passthrough.
- Protect guest and authenticated endpoints with appropriate abuse controls and concurrency/cost limits. Model/free-credit exhaustion stops the run; there is no automatic paid fallback.
- Stream errors and partial results honestly. “Research complete” requires verification/coverage gates; it is not a timer animation.
- Separate product/audit records, graph checkpoints, and observability. Define retention/deletion, privacy notice, backup/restore, dependency/security checks, and deployment rollback before public launch.
- Run frozen-corpus evidence evals, prompt-change evals, consistency tests, fault/reconnect/recovery tests, cross-user/guest isolation tests, and cost/latency measurements. Multiple researchers require a measured advantage over the baseline.

## Delivery sequence

| Slice | Deliverable | Done when |
|---|---|---|
| 1. Chat and run contract | Conversational intake, typed state/events, optional identity, signed-in automatic records | No project/save/scope wizard; guest writes no durable activity; identity boundaries and idempotency tests pass |
| 2. Real streamed agent | One configured model provider, bounded clarifications, real token/stage streaming, cancellation | A real response streams; failures and stop are tested; no simulated thinking; zero-new-cash policy enforced |
| 3. Evidence-backed research | Controlled source acquisition, one researcher, provenance, verifier, comparison | A bounded real pilot returns traceable findings and explicit unknown/conflicting results; held-out eval gates pass |
| 4. Durable execution | Worker, signed-in checkpoint/event replay, reconnect/resume, human review | Restart/disconnect does not duplicate work or acceptance; guest limitations remain explicit |
| 5. Runtime integrations | Routing/cost accounting, external/internal MCP, Langfuse/OTel | Permission/auth/budget/error paths are tested and configured signed-in traces reach Langfuse without sensitive payloads |
| 6. Public release | Selected hosting, delivery pipeline, abuse/privacy/recovery controls | Security, load, backup/restore, smoke/rollback, cost, and evidence-quality release checks pass |

Security, budgets, and eval design begin in slice 1; later slices validate and expand those controls, rather than introducing them after unrestricted model/tool calls.

## Current state and immediate decision

The repository currently implements form-based scope validation, optional GitHub sign-in, manual drafts, PostgreSQL ownership/audit, and CI. It does not yet implement a chat agent, live research, SSE run updates, durable workers, model routing, MCP, or Langfuse export. Do not call the existing prototype production-ready.

The unfinished automatic-form-history spike has been set aside; no new schema migration was applied to the user's development database. The next implementation should start from this chat-first contract rather than finish another form workflow.

The user confirmed Groq API access/free quota for initial testing; additional providers may follow. Use the official Groq SDK/API and select a currently supported model after checking tool/structured-output/streaming requirements. Store credentials only in ignored environment files. An API key posted in chat must be revoked and replaced privately before use.

Confirm search/acquisition access, a bounded real pilot (the user's vector-database comparison is a candidate), and model/tool/eval call limits. Default new cash spending remains zero. Rate-limit/quota errors stop or pause with a clear message; they never activate a paid provider automatically. Free hosting and model quotas are constraints to validate, not promises of unrestricted production capacity.

## Sources checked

- [LangGraph streaming](https://docs.langchain.com/oss/python/langgraph/streaming): graph updates, custom events, and model message streams.
- [LangGraph persistence](https://docs.langchain.com/oss/python/langgraph/persistence): thread checkpoints and recovery/continuity.
- [LangGraph interrupts](https://docs.langchain.com/oss/python/langgraph/interrupts): durable human input/review boundaries.
- [Langfuse trace IDs](https://langfuse.com/docs/observability/features/trace-ids-and-distributed-tracing) and [user attribution](https://langfuse.com/docs/observability/features/users): execution correlation separate from application history.
- [Groq quickstart](https://console.groq.com/docs/quickstart), [supported models](https://console.groq.com/docs/models), and [rate limits](https://console.groq.com/docs/rate-limits): verify SDK/model capabilities and account limits during the first live-model slice.
