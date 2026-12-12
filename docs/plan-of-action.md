# AI Technical Vendor Intelligence: plan of action

Date: 2026-12-04 (Asia/Calcutta)

## Build versus adopt survey (2026-12-08)

Rule (Agents.md, "Check before you build"): before writing code, check what LangGraph/LangChain, the Claude API and Bedrock, Langfuse, the MCP SDK and established projects already provide. Sources: official docs read on 2026-12-08 by three research passes plus the Claude API reference. Items marked unverified were not confirmed in verbatim doc text.

| Need | Finding | Decision |
|---|---|---|
| Verify-and-iterate loop (gaps, follow-ups) | No built-in for a custom StateGraph. LangGraph documents the evaluator-optimizer pattern, loop termination and `RemainingSteps`. Deep Agents `RubricMiddleware` is a single agent revising its own output (max 3 iterations), not a lead dispatching targeted follow-ups. No no-progress detection is documented. `langgraph-supervisor` is deprecated. | Adapt: build the loop as the documented pattern; use `RemainingSteps` and `recursion_limit` instead of ad hoc counters; add a small no-progress check ourselves. |
| Timeouts, retries, fail-soft nodes | Node `timeout`, `retry_policy`, `error_handler`, `set_node_defaults`, `CachePolicy` and `RunControl` graceful shutdown exist in langgraph 1.2, with an idempotency section. | Adopted selectively (see below): `error_handler` and `idle_timeout` on the researcher, `error_handler` on pricing, `RemainingSteps`. Not adopted: `retry_policy` and node `timeout` on model nodes, because the SDK already retries and every model call already has a timeout. |
| Researcher tool loop and context management | LangChain v1 `create_agent` with middleware (`SummarizationMiddleware`, `ContextEditingMiddleware`, `ModelCall/ToolCallLimitMiddleware`, retry middleware). Docs show middleware only with `create_agent`; use on a custom StateGraph is unconfirmed. It needs LangChain chat models (`ChatAnthropicBedrock`, `ChatBedrockConverse` are beta). | Spiked (see below): quality and time were equal, and the framework only matched our cost once the custom loop also used prompt caching. Keep the custom loop; revisit if we move to LangChain chat models. |
| Prompt caching and context | Bedrock supports prompt caching (GA) and context editing and compaction (beta). Our researcher rebuilds its context every step, which defeats prompt caching. | Adopted: cache markers on the stable system prompt and tools. Append-only history and context editing proved unnecessary (see the spike). |
| Pacing the model by token budget | Claude task budgets are beta on the Claude API, Claude Platform on AWS, Vertex and Foundry, and not available on Amazon Bedrock. | Not available on our platform. Decide whether any run should use the Anthropic API or Claude Platform on AWS. |
| Anthropic server-side agent features | Managed Agents (outcomes, multi-agent), server web search/fetch, programmatic tool calling, Message Batches and server-side fallbacks are not on Bedrock. | Not adoptable on Bedrock; keep our own orchestration and Exa/own fetch. |
| Durable execution | `PostgresSaver` and durability modes are documented and GA. LangSmith Agent Server (queued runs, cron, threads, resume) is a LangSmith product; self-hosting terms are unverified. | Adopt `PostgresSaver`; check Agent Server licensing before deciding between it and our own worker. |
| Tracing | The Langfuse LangChain `CallbackHandler` traces LangChain runs only, not raw Anthropic or Groq SDK calls. OpenTelemetry instrumentors cover the Anthropic and Groq SDKs; Bedrock through the Anthropic client is not documented. Masking (`mask_otel_spans`) is documented. Docs describe SDK v5 in places; we have 4.18. | Adapt: replace hand-written spans with the documented instrumentation, add masking, add a custom price definition for Bedrock model ids. |
| Repeat-N evaluation | `run_experiment` on datasets with run comparison and CI gating is documented; a repeat flag is not. | Adopt: run an experiment N times with distinct run names instead of a custom runner. |
| Internal MCP server | MCP Python SDK v2 `MCPServer` mounts in FastAPI via `streamable_http_app()`, with a `TokenVerifier` for the resource-server side. Gotchas: the host lifespan must run the session manager; non-local hosts need allowed hosts configured. No JWT verifier is built in. | Adopt the SDK; reuse our Supabase JWT verification as the `TokenVerifier`. |
| Existing MCP servers | Reference Fetch server (MIT, "not production-ready", blocks private IPs, checks robots) and Brave Search (needs an API key). No pricing or product-data server found. | Keep our hardened fetch and Exa; revisit Brave only if Exa limits bite. Pricing extraction stays ours. |
| Model router | LiteLLM Router gives config-driven routing, per-error retry policies, explicit fallbacks and cost callbacks. LangChain `init_chat_model` documents no fallback. Bedrock cross-region profiles handle region, not model fallback. | Adopt LiteLLM Router as a provider adapter when a router is needed; do not write one. |
| Open-source research agents | `open_deep_research` was archived on 2026-08-21. `deepagents` is active (sub-agents with isolated context, `examples/deep_research`, `rubric_middleware`). | Reference only; do not adopt as a dependency. |

Findings that change the roadmap: the researcher loop and context handling should be spiked against `create_agent` first; reliability primitives replace our hand-written guards; prompt caching is a cost lever we are currently defeating; task budgets are not available on Bedrock.

### Report writer (2026-12-08)

Check before build: the report needs no new framework. Structured model output through the
provider adapters (`output_config.format` on Bedrock, strict JSON schema on Groq) and the
existing independent check (`verify_recommendation`) are adopted unchanged. What is built is
plain code, because the project rules keep arithmetic and derivations out of the model.

- Model proposes (`agents/writer.py`): the choice or abstention, a rationale, and three lists:
  tradeoffs, risks, and evidence that would change the decision. Each item cites findings as
  vendor_id/requirement_id. An item with no real citation is dropped and the report says so.
  The verifier now sees every cited finding, including those behind the lists.
- Code derives (`domain/report.py`): `decision` (recommend, conditional or abstain),
  `conditions` (stated needs of the chosen vendor not yet verified as met), `unknowns`
  (unknown or conflicting cells with the verifier's reason), `sources` (one entry per vendor
  and page, with every evidence id), and the hard-constraint gaps appended to "what would
  change this decision". Eligibility for a choice is unchanged: every hard constraint met.
- Contract: new fields on `Report` all default, so stored reports still load. Prompt version is
  evidence-research-v6. The report page shows the decision, conditions, the three lists,
  unknowns and sources.
- Live check on Groq (synthetic findings, free tier): the first run failed because strict
  schemas need every property in `required`; `strict_schema` in `providers/groq.py` fixes it.
  The model then abstained over an unmet preference and wrote vendor ids in prose; the prompt
  now treats a preference as a tradeoff and asks for names. After that the lists came back
  cited (1 tradeoff, 2 risks, 2 changes, none dropped) and the opt-in recommendation eval
  still passes. A full run through the app with real search is not done yet.
- Not done yet: an eval that compares report quality across prompt versions (plan step 6).

### LangGraph checkpointer, threads and thread ids (2026-12-09)

Foundation for interrupts, time travel, resume and the store: every signed-in chat turn now runs
under a Postgres checkpointer with `thread_id` = the conversation id.
- Chat graph: `build_chat_graph(checkpointer)`; guests use the same graph with no checkpointer (they
  are deliberately not stored). Signed-in turns run with `durability="sync"`, so each step is on
  disk before the next starts. The research graph runs inside the chat graph's `research` node and
  inherits the checkpointer, so a run killed in the writer resumes there: the spike and the offline
  tests show only the writer and its check run again (the plan, 10 researcher steps, 2
  verifications and the review do not).
- Source of truth: unchanged. The conversation tables hold what the user sees (messages, brief,
  report) and ownership, request ids and the audit trail, and are passed in every turn; the
  checkpointer holds execution state (in-flight research, pending tasks, step history). The thread
  id is only used after `ChatStore.prepare` has shown the caller owns the conversation.
- Lean state: `Bundle` no longer holds fetched pages. It keeps the 600 characters around each
  excerpt (`contexts`) and the page urls. The researcher's own tool loop is compiled stateless
  (`checkpointer=False`): it can run 80 steps with a workspace that grows each step, so a crashed
  candidate restarts instead of persisting every step and the page text it read. A test confirms a
  40-paragraph page leaves only the excerpt and its window in saved state.
- Serializer: an explicit allowlist of our own state classes (`storage/checkpoints.py`), because a
  checkpoint is read back from the database. The library otherwise warns that unregistered types
  will be blocked in a future version.
- Tables: migration 0005 runs the library's own `setup()` and applies the same row-level security
  and revokes as the chat tables; a CI test checks every `checkpoint*` table, so a table a later
  library version adds cannot slip through. A new migration is needed if one does appear.
- LangGraph 1.2.25 quirk (found by CI, not by the first offline tests, which did not use
  `durability="sync"`): a graph compiled with `checkpointer=False` that runs inside a parent using
  `durability="sync"` inherits "sync", waits for a checkpoint write it never makes, and raises
  `AttributeError: ... '_put_checkpoint_fut'`. Our error handler turned that into "research
  incomplete" for every candidate. The researcher loop now runs with `durability="async"` set
  explicitly, and a test runs the whole chat graph with `durability="sync"` as the API does.
- Alembic: the library's tables are excluded from schema comparison and autogenerate
  (`library_table_filter`), since the library creates and versions them.
- Per-turn reset: saved state survives turns, so the API sends `followup: False` every turn
  (otherwise a follow-up would route the next turn to the answer step).
- Windows: psycopg async cannot use the default Proactor loop. Start the API with
  `--loop vendor_intelligence.api.loop:new_loop` (README updated); tests set the selector policy.

Not done yet, in order: a resume path (an endpoint or button that continues an interrupted thread:
the thread is resumable, nothing triggers it); pruning old checkpoints (they grow per turn; the
docs suggest a cron job); time travel as a dev tool; `interrupt()` before research; moving the
transcript and brief onto the thread instead of the tables. Not tested here: the Postgres tests
(the new ones included) run only in CI, because this machine has no local database; the
checkpointer connection path with the real production options (`statement_timeout`) is untested.

### Full traces, cost and logs (2026-12-10)

Goal (owner): every run visible in Langfuse with input, output, intermediate steps, each model call
with tokens and cost, and the run total.
- One trace per turn (trace id = run id; `chat.turn`, or `chat.resume`), grouped by conversation as a
  Langfuse session, tagged with provider and signed-in or guest, versioned by the prompt version.
  Underneath: a span per graph node, a generation per model call, a tool observation per tool call.
- Content: with `LANGFUSE_CAPTURE_CONTENT` on, the root shows the user's message and the reply; each
  generation shows exactly what the model was given (system prompt and data) and what it returned;
  a researcher step shows only what it added (the first step also shows the prompt, so the growing
  history is not repeated up to 80 times); each tool call shows its arguments and result; a failed
  call still shows its input. Everything passes through the secret masker and is clipped at
  `LANGFUSE_MAX_FIELD_CHARS` (one oversized field makes Langfuse drop the whole batch). This reverses
  the earlier rule that traces carry no content; the rule now says the owner controls it.
- Cost: `observability/pricing.py` computes dollars from tokens with cache reads and writes priced
  separately. Only a price read from a source is built in (Claude Sonnet 5.5: $2 in, $10 out, $0.10
  cache read, $2.50 five-minute cache write per million tokens, from Anthropic's pricing table); other
  models are priced by `MODEL_PRICES_JSON` or show no cost. Langfuse gets `cost_details` explicitly
  (its docs: ingested costs take priority), so it does not need to know the model. Each recorded step
  has `cost_usd`, the stream's usage events carry it, the run total is stored in `chat_runs.usage` as
  `cost_micro_usd`, and the completed event carries `cost_usd`. These are list-price estimates; a cloud
  provider's own rate or free-tier use can differ. Groq's price was not found on its pricing page, so
  `openai/gpt-oss-120b` has no built-in price.
- Logs: the package logger now emits INFO (it was being dropped), with `run_started` and
  `run_completed` JSON lines carrying run and conversation ids, tokens, cost and latency, never content.
- Guests: exported only with `LANGFUSE_TRACE_GUESTS` and without a user id.
- Fixed on the way: a context variable reset in `trace_turn` raised when a cancelled stream was
  finalised in another context; the cancellation test caught it.

### Resuming interrupted runs (2026-12-10)

The checkpointed thread can now be continued by the user.
- API: `POST /api/v1/chat/conversations/{id}/resume` with a `request_id` streams the same events as
  a new turn but sends no input (`graph.astream(None, thread)`): the thread continues at its saved
  step. The conversation detail gains `resumable`, true when the user's message has no reply, the
  last run did not complete and is not still running (300 s), and the thread has steps left
  (`state.next`). Ownership is checked before the thread is looked at. A resume is its own run
  record (`user_input` "(resume)", routing `resume_of` = the interrupted run), adds no message,
  and is idempotent on `request_id`. The streaming body of `/stream` is now a shared `respond`.
- UI: a "Resume where it stopped" button on a signed-in conversation that reports `resumable`.
  The send flow was split so resume reuses all stream handling.
- What it resumes: failures that propagate (quota or a provider error at the plan step, a killed
  process, a dropped connection). Failures later in research are absorbed by our error handlers
  and end in a partial report instead, by design, so there is nothing to resume there.
- Offline tests (in-memory saver): a crash resumes at the failed node with no research repeated;
  an ordinary error at the plan step leaves `next = ("research",)` and the resume runs the plan and
  the writer only. Postgres tests for the endpoint (failed turn, resume, replay, run records,
  ownership, nothing to resume, guest refused) run only in CI.
- Not done: pruning old checkpoints; a "stopped by you" run is resumable too, which may want its own
  wording. The old hard cap of 5,000 recorded steps per run is removed (2026-12-10); run length is
  bounded by the step budgets and loop limits, not by how many routing records are kept.

### Live stress test: five vendors, thirteen requirements (2026-12-12)

`backend/evals/run_live.py` runs a plain-English brief through understanding and research with the
real model and live web, no sign-in or database. Case: `evals/live_cases/b2b_auth.txt` (Clerk, Auth0,
Supabase Auth, WorkOS, Keycloak; 50,000 MAU, 20 SSO connections, EU residency, a $1,500 cap).
Run 1 (Bedrock Sonnet 5.5): 55 cells, 34 met / 1 unmet / 20 unknown, 127 excerpts from the vendors'
own domains, 112 model calls, $3.23, 253 s, an honest abstention. It exposed:
- A false "met" on the budget: Auth0's Free plan was "$0 within the cap" while the same table marked
  it over its plan limit at this volume. Fixed: a plan the volume outgrows never fits, and the unmet
  wording separates "too dear" from "cannot serve this volume".
- WorkOS "SAML SSO with SCIM" came back unknown: the verifier rightly refused one half to cover both.
  Fixed in the understanding prompt (v6): joined capabilities become one item each.
- Clerk's price check failed structured-output validation with no hint why. Likely a long explanation
  over a 200-character cap; the caps on model-written explanations are removed and the failure now
  names the field (never the content). Price plans set aside now show the checker's reason.
Run 2 (same brief, after the fixes): 65 cells over 13 requirements, 35 met / 1 unmet / 29 unknown, 104
excerpts, 58 calls, $1.71, 152 s. WorkOS now shows SSO and SCIM separately, both met. Clerk was all
unknown because the keyless Exa search hit its free rate limit (the run said so and guessed nothing);
searches now retry with a growing pause. Two more fixes followed:
- A buyer's deadline or effort ("ship in six weeks, setup effort matters") cannot be confirmed from
  vendor documentation, so the understanding prompt (v7) records it as context plus a preference to
  compare (quick start, hosted UI, SDKs), never a hard constraint that blocks every recommendation.
  Checked live with three new understanding cases (deadline, joined capabilities, named vendors).
- A price plan can carry fees the plan model cannot total (Supabase's per-SSO-user charge): the new
  `other_charges` field makes such a plan a minimum, so its base price is never shown as the full
  cost or as "within the cap".
A clean run needs `EXA_API_KEY`.

### Read-only GitHub through MCP (2026-12-11)

Adopt: GitHub's own MCP server (`https://api.githubcopilot.com/mcp/`, Bearer token, `X-MCP-Readonly`
and `X-MCP-Toolsets` headers, per its README and remote-server doc) through the official `mcp` SDK we
already use for Exa; nothing custom on the protocol side. The tool names and arguments in the README
were read partly from a summary, so they are checked against the live `tools/list` at run time and by
`backend/spikes/github_mcp_live.py`; not yet run live (no token on this machine when it was built).
- `tools/mcp_registry.py`: servers from config (`GITHUB_MCP_TOKEN`, `MCP_SERVERS_JSON`), https only,
  a server without its token is left out. A tool is offered and callable only if it is on the server's
  allowlist (GitHub: file contents, releases, tags, commits, issues, repository search). No write tool
  can be reached, whatever the server offers. Own token only; no redirects; 40 s and 2 MB per call.
- `tools/github.py`: a result becomes a page in the researcher's workspace (so findings cite exact
  passages) at its github.com address. It is official only when the repository's owner is the GitHub
  organization verified for that vendor (the one whose listed website matched its official domain; now
  kept by `verify_identity`); anything else is community and cannot establish security, pricing or
  contract facts. Search results never speak for a vendor.
- The researcher is told the verified organization(s) and when to use the tools (lock-in: license,
  release cadence, activity, export paths). Offered only when the server is configured.
- Tests use an in-process stand-in server. Not tested: the real server, its auth scopes, rate limits.
- Next, when wanted: other read servers in `MCP_SERVERS_JSON`; writing results out (Notion, Linear,
  Slack, GitHub issues) through the same approval card as the questions.

### Cost without a spending limit, named vendors, product domains (2026-12-10)

Found by validating a real run (Clerk, Auth0, Supabase Auth; Bedrock, $0.58, 114 s):
- The brief dropped the three names, so the lead chose Auth0 and Firebase. Fix: `Brief.named_options`
  (names copied from the user's own words, anything else dropped), the plan prompt, and `honour_named`
  in code: two or more named options are the comparison.
- Auth0 found no official docs because its company was set to "Okta" and only `okta.com` was trusted.
  Fix: the product name and the company are each verified and every domain that passes is trusted
  (`ResearchSources.known_as`, `official_domains`); search runs once per domain, fetch uses the
  domain the page belongs to.
- Pages over the size limit are read up to it and the report says so (`Page.truncated`), instead of
  being refused. Not built: reading a page in sections.
- Price was never researched or computed: pricing was brief "context", and the cost step returned at
  once unless the buyer gave a hard monthly cap, so a price-sensitive buyer with no cap got no cost
  comparison, and the recommendation ignored price. Fix: a built-in requirement `cost` ("published
  pricing ... priced at their usage") is added whenever the buyer gave no spending limit; researchers
  always record price plans; `price()` always computes (a limit only adds the "fits" verdict); its
  finding is `met` with the computed figure (cheapest plan that could be priced) or `unknown` with the
  reason; the writer prompt says to weigh those findings when price matters. The state field
  `computed_requirement_id` names the row code computes (the buyer's limit, or `cost`).
- When no usage numbers are stated, the first pause also asks "What usage should I price?" (kind
  `cost`, free text, skippable). The answer goes through the same verified-numbers extraction as the
  brief. Guests are not asked: plans priced by volume show "needs usage numbers".
- A report whose cost cell is unknown is now "conditional", not "recommend": the price is unverified.
- Also removed: the quantity (6), price-check (10) and plan passage (6) caps in the pricing models.

### Limits removed or raised for full-capability testing (2026-12-10)

Owner's direction: test full capability first. Removed (old value in brackets); put back later only
with a measured reason.
- Plan and brief shape: candidates per plan [max 5], requirements per plan and brief [max 10],
  findings and checks per model call [max 10], follow-up decisions [max 40], evidence ids per finding
  and quotes per finding [max 4].
- Researcher tool arguments: queries per search [3], URLs per fetch [4], queries per find [3],
  passages per read [6], passage ids per finding [4] and per price plan [6]; the researcher's
  earlier-steps window [last 40]; search results kept per query [5]; passages returned by find [6, now 20].
- Parallelism: research workers at once [2, now unbounded], model-call semaphore [2, now 16 via
  `MODEL_CONCURRENCY`], chat requests at once [2, now 16 via `CHAT_CONCURRENCY`]. Providers' own rate
  limits still apply.
- Loops: follow-up gap rounds [2, now 5 via `MAX_GAP_ROUNDS`, the no-progress rule still ends it early];
  questions per candidate [2, now 4], per run [8, now 20], pauses [3, now 6].
- Fetch: page size [2 MB, now 25 MB: the Identity Platform pricing page exceeded 2 MB and was refused],
  per-request time [8 s, now 20 s], search response size [60 kB, now 1 MB].
Kept on purpose: SSRF protection, public HTTPS only, no cross-domain redirects (three same-domain
ones allowed), robots, the 25 MB and time limits above as security guards, `agent_max_steps` 80 and the
run timeout as termination guards, the researcher idle timeout, and the Bedrock output-token
settings (8,000 agent / 16,000 structured: a required request parameter, truncation is a risk to
watch, unverified for Sonnet 5.5's maximum). Also kept: how much of the conversation a researcher
sees per step (last three turns plus the ledger): it is context management, not a cap on research.

### Asking the person mid-run (2026-12-10)

Goal (owner): when an agent reaches a decision it cannot make alone, it stops and asks, and the
same run continues from the answer; it is not a second research run.
- Check before build: LangGraph's `interrupt()` + `Command(resume=...)` is the platform feature
  (adopt). `backend/spikes/nested_interrupt.py` showed an interrupt raised inside the nested research
  graph pauses the whole thread, surfaces as an `updates` chunk and in `state.tasks[].interrupts`,
  and resumes without repeating finished steps; only the interrupted node re-runs from its top.
- Who decides: the code decides *where* a run can stop; the agent decides *whether* to ask. A tool
  loop cannot pause, so a researcher has an `ask_user` tool (offered only when the run can ask) that
  queues a question in its workspace and carries on; the `ask` node after `verify` batches every
  queued question into one pause. Three pause points: `confirm_plan` (the lead chose candidates the
  buyer did not name: untick, add your own), `ask` (researcher questions: edition/deployment, vendor
  identity, a usage number), and `approve_follow_up` (before another gap round once the run has spent
  `FOLLOW_UP_APPROVAL_USD`, default $0.10; negative never asks).
- Rules in code, not prompts: answers are the buyer's words about their situation and are added to
  the buyer context, never to evidence or findings; every question has a skip and says what skipping
  does; a cost answer re-extracts the usage scenario (numbers must still appear in the buyer's own
  words); limits that keep a run from asking forever (2 questions per candidate, 8 per run, 3 pauses);
  duplicate questions are dropped; guests cannot pause (no checkpointer), so they are never asked;
  `HUMAN_QUESTIONS=off` turns it off.
- API: a paused run ends its stream with a `question` event and `completed.awaiting_input`, and the
  assistant message holds the question text. `GET /conversations/{id}` gains `pending_questions`
  (from the checkpoint). `POST /conversations/{id}/answer {request_id, answers}` checks the answers
  against the questions in the checkpoint, then continues the thread with `Command(resume=...)`. The
  transcript line for the answers is written by the server from what was asked, and joins the
  transcript only when the run finishes, so a failed attempt leaves the question open. The same
  request id again replays the first answer. A repeated question after a "pick at least two" answer
  pauses again.
- Working notes (page text, ledgers, verifier cache) live in the request's context, which is gone when
  the answer arrives. `graph/paused.py` holds them in this process for an hour so the follow-up
  researches only the asked requirements; after a restart or a long wait the candidate is researched
  again from the start (slower, not wrong). Spend shown in the follow-up question resets the same way.
- UI: a question card (options, your own answer, skip and what skipping does) under the transcript;
  the message box waits while a question is open; it survives a reload; a failed answer shows the
  question again.
- Tests: unit tests of the contract and rules; Postgres flow tests (pause, bad answers, answer, replay,
  skip, "keep two to five", researcher question with a focused follow-up, restart, spend gate both
  ways, guest); browser tests (card, reload while waiting, answer, skip). Existing tests run with
  questions off by default (`no_questions` fixture).
- Not done: asking from the report writer (no eligible candidate, ties), a hard-constraint failure
  gate, per-run budget gate, and a question about vendor identity raised by the code itself rather
  than by an agent. The spend gate counts spend in this process only.

### Follow-up conversation and session state (2026-12-09)

Problem found: once a report existed, every message went through the requirements-understanding
step, which saw only a verdict overview and was told never to state vendor facts. It could not
answer "why this vendor?" or "how was $45 computed?" from evidence, and at worst answered from the
model's memory. That overview (`report_summary`) was also cut at 5,000 characters, a cap I
introduced on 2026-12-07 with the first chat-to-research commit and missed when the other caps
were removed; the cut could end mid-JSON.

Built:
- Grounded answer step (`answer` node in the chat graph, `domain/followup.py`): a message that is
  a pure question about an existing report (understanding returns respond, no brief) is answered
  from the verified report alone: claims, excerpts, costs, unknowns, earlier comparisons. The
  answer names the findings it rests on (validated in code), passes an independent check, gets one
  redraft with the check's reason (`max_answer_attempts`), and otherwise says it will not guess.
  `not_covered` says what the report lacks. The model never does arithmetic: what-ifs are refused
  and pointed to a revised comparison. A correction still revises the brief, and acceptance still
  accepts. Replies link `[n]` to the report's numbered sources.
- Where the report comes from: signed-in turns load the stored report for the conversation; a
  guest's browser sends its copy, accepted only if its hash equals `report_hash` in the signed
  state (otherwise ignored, with a plain "can't open the report" reply).
- Session state carries a `RunSummary` per finished run (`domain/session.py`, plain code, one line
  per cell, nothing cut to a size) instead of the truncated overview. A revised brief now keeps
  the summaries (a fresh state used to drop them); acceptance marks the last run; the next run's
  lead sees the previous comparison and keeps its candidates unless the new requirements call for
  others; the report lists what changed since it (moved, new and gone cells, changed decision).

Live check (Bedrock, Claude Sonnet 5.5, prompts understanding v4 and research v11, a known report):
grounded and cited answers for "why Alpha over Beta" and "how was $45 computed", an explanation of
`unknown` with no citations, a refusal to compute a doubled-volume cost, "does Beta support SAML"
answered as unknown rather than absent, a question about a vendor not in the report declined
instead of answered from memory, and a new requirement routed to the brief-revision path. The
requirements-understanding eval still passes 4 of 4 on Groq.

Not built, in order I would do them: researching something new from the chat (a focused researcher
on the existing workspace for the added vendor or requirement, instead of a full rerun);
deterministic cost what-ifs (recompute with a changed volume, no model arithmetic); evidence reuse
across runs; compacting a long conversation. Known limits: the guest token still has a 32,768
character cap and each run adds about 2 KB, so roughly fifteen runs; guests keep only the current
report in the browser (earlier runs are summaries only); the signed-in report lookup and the new
signed-in test need the CI database, and the `[n]` links have no browser test yet.

Check before build for the session state (done after the fact, 2026-12-09; LangGraph docs read:
persistence, checkpointers, add-memory, stores). The follow-up work used only basic graph features
(a node, a conditional edge, custom stream events, the runtime context). Session state is hand
built: `IntakeState` in the conversation's JSONB column, history in `conversation.messages`, and for
guests a signed token. What LangGraph offers instead, and the decision for each:
- Checkpointer with `thread_id` (short-term memory; `PostgresSaver` / `AsyncPostgresSaver` from
  `langgraph-checkpoint-postgres`, `setup()` once, snapshot at every super-step). Adopt for durable
  research runs and `interrupt()` acceptance (plan step 4), not as a replacement for our session
  tables yet: those give owner scoping, idempotent request ids, replay and an audit trail, and the
  docs describe no tenant isolation beyond `thread_id` and store namespaces. Not applicable to guests:
  they are deliberately not persisted, and the in-memory saver is process-local. Needs its own
  decision, with pruning of old checkpoints.
- `RunSummary` stays: it is domain data (verdict per cell, decision, what changed), not a message
  summary, so no LangGraph feature produces it.
- Store (`PostgresStore`, cross-thread, namespaced): adopt for the shared evidence cache and a
  user's standing requirements.
- Long conversations: the docs offer `trim_messages`, `RemoveMessage` with the `add_messages`
  reducer, and a summarize node; `SummarizationNode` is not in LangGraph core, it comes from the
  separate `langmem` package. Adopt (langmem) when conversation compaction is built.

### Citations and downloads (2026-12-09)

Check before build (Claude docs, read 2026-12-09):
- Native citations: supported on Amazon Bedrock, both endpoints (the citations page lists
  Bedrock and `bedrock-runtime` as stable). The API parses them, so each is a valid pointer into
  the supplied documents, and `cited_text` is not billed as output. One catch from the same page:
  enabling citations on any document together with `output_config.format` returns a 400, and our
  writer is a structured-output call. Adopted for the explanation only, as a separate plain-text
  call; the structured recommendation, its checks and the eval-scored fields are unchanged.
- File creation: the Bedrock page lists Files API, code execution and Agent Skills as not
  supported there. They exist on the first-party API, Claude Platform on AWS and Foundry. Claude
  Platform on AWS bills through AWS and needs a workspace id (`ANTHROPIC_AWS_WORKSPACE_ID`),
  which `.env` does not have. Decision: build the downloads as plain code from the structured
  report instead. They work the same on Groq and Bedrock, cost nothing per file, and are
  reproducible. Revisit Claude Platform on AWS if we want model-written documents.

Built:
- Every evidence record is a numbered citation (`report.citations`) with a link that opens the
  source page and highlights the exact excerpt (a browser text fragment; browsers that lack it
  open the page). Findings, tradeoffs, risks and conditions show [n] markers.
- Explanation with native citations (`domain/narrative.py`, `BedrockProvider.narrate`): each cited
  finding is supplied as one document, claim first and excerpts after, so a citation names an
  exact block. A citation survives only if its document exists and its text is exactly a block we
  supplied. The prose then goes through the same independent check; if there is no valid
  citation or the check rejects it, the standard rationale is shown and the report says why.
  Bedrock only for now; other providers keep the standard rationale.
- Downloads (`exports/`): one neutral document built from the report, drawn as Word, Excel or
  PDF. Stateless endpoint `POST /api/v1/reports/export/{pdf|docx|xlsx}`, proxied by a Next route
  with the same origin, size and JSON checks as chat. Text from pages and models is data:
  Excel cells are forced to text (no formulas), PDF markup is escaped, only https links are
  clickable, and the file name is fixed. The PDF uses built-in fonts, so non-Western characters
  print as `?` there; Word and Excel keep full Unicode.

Live check (Bedrock, Claude Sonnet 5.5, prompt v9, two frozen cases): both explanations came back
sentence by sentence, every factual sentence cited to a finding or excerpt, all citations valid,
the check accepted both, accuracy unchanged at 1.00. Not yet measured: how often the check
rejects a cited explanation, and the extra cost (one more call plus one check per run).
Not tested: the browser download (the Playwright test needs the CI database), and a real run
through the web app.

Employer note: folders named `neurasix-agno*` exist on this machine. They were not opened or
used; the public repo takes no employer code or documents.

### Eval harness and retry loop (2026-12-09)

Built: `evaluation/scoring.py` (plain code, unit-tested) and `backend/evals/run_eval.py --live
--runs N [--case id]` over four hand-labelled, self-authored corpora in `backend/evals/corpus/`
(CC0, fictional vendors: conflicting sources plus an injection attempt, a clear winner, a vendor
with no documents, casually phrased requirements). Per run it scores verdict accuracy, unsafe
false-`met` verdicts, whether every excerpt exists in the page that was served, uncited
verdicts, unresolved references, whether the decision is one the case allows, accuracy per
confidence level, cost and time; across runs, verdict consistency. Results are written to
`backend/evals/results/` (ignored by git).

Check before build: Langfuse `run_experiment` could host the datasets and scores, but the core
checks must run offline and deterministically, so the scoring is plain code. Uploading results
to Langfuse as experiment scores can come later.

Baseline (Bedrock, Claude Sonnet 5.5, prompt v7, 2 runs per case): excerpt validity 1.00, no
uncited verdicts, every decision allowed. Two cases scored 0.92 and 0.75. The 0.75 was a loose
label (the page said an EU region exists, the requirement said data must stay in the EU), and
the cedar case had a page that only addressed the Starter edition for a whole-vendor
requirement. The model's `unknown` was defensible both times, so the two fixture pages were
made explicit; the model was not changed. One run in seven also returned a false `met` on the
unpriced budget row; it did not recur in five more runs, so it is watched, not fixed.

After (prompt v8, retry loop, derived confidence): accuracy 1.00 on all four cases, no false
`met`, consistency 1.00, excerpt validity 1.00. Read this carefully: most of the move from
baseline is the fixture fixes, not model behaviour, and these small cases never made the
checker reject a draft (corrected 0, failed 0), so the retry loop was not exercised live. It is
covered by unit tests (reject then accept with the reason fed back; stop at the attempt limit;
no retry on provider failure). The earlier live rejections came from the larger vector case,
which is not in the corpus yet. Accuracy by confidence: moderate 28/28, limited 10/10, high
2/2 (only one case has two official pages), so calibration is not yet informative.

Retry loops now in the system: evidence gaps (verifier to lead, up to 2 rounds, unproven
benefit) and recommendation redraft (one retry with the checker's reason, bounded by
`max_synthesis_attempts`). Confidence is derived: high needs two distinct official pages.
Not built: re-dispatching a crashed researcher (its unresolved cells already reach the gap
loop), and confidence-triggered retries (no decisive verdict is `limited` today, so there is
nothing to trigger on).

### Langfuse tracing: verified and structured (2026-12-09)

Already built earlier (hand-written spans for signed-in runs, usage only). Today's check
against a real Langfuse Cloud project (SDK 4.18, server 4.95):
- Export works. Readback was never confirmed before because Cloud removed the v3 read
  endpoints (`/api/public/traces`, `/observations`) on 2026-11-16 and now answers 410. Use
  `GET /api/public/v2/observations` with `traceId`, `fromStartTime` and `fields`.
- Before: one `chat.turn` span with flat model spans; researcher tool calls untraced.
- Now: `chat.turn` > `node.<name>` span (lead, research, verify, review, price, synthesize)
  > model generations and `tool.<name>` spans. Every span carries `node`, `round` and, for
  research, `candidate` as metadata. Usage and model name are on the generations. A live run
  with synthetic content produced 32 observations, nesting depth 2, and no input or output
  text on any of them. Guests export nothing (tested).

Check before build, decision: the Langfuse LangGraph `CallbackHandler` is not adopted.
Reason: it records each node's input and output state by default, and that state holds the
brief and evidence excerpts, which the project keeps out of traces. The docs show masking
only through `mask_otel_spans` and do not say that hook covers the Python handler's spans, and
the docs describe SDK v5 while we run 4.18. The node spans above give the same grouping with
names and counts only. Revisit when the SDK is upgraded.

Not done: a Bedrock model price definition so Langfuse shows cost (usage is sent, the model
id is not in its price list); `OTEL_SERVICE_NAME` (spans show `unknown_service:python.exe`);
a `session_id` per conversation; the metadata also carries the SDK's own public key and
scope fields, which are not secrets; experiments and scores for evals (plan step 6).

### Gap loop A/B and writer rejections (2026-12-09)

Harness: `backend/evals/run_gap_loop_ab.py --live --case vector --rounds N` (real search, Bedrock,
opt-in). One brief, three named vector databases, loop off versus on. Single runs, so only
indicative; keyless Exa, no API key.

| Loop | Seconds | Model calls | Input tokens | Cells met / unknown |
|---|---|---|---|---|
| off (0 rounds) | 82 | 31 | 144k | 9 / 3 |
| on (up to 2) | 103 | 43 | 184k | 7 / 5 |

Result: for the second pair in a row the loop cost about a quarter more and resolved no extra
cells. It stays on for now (it is bounded and the design is sound), but it has not earned its
cost; the next step is repeated runs on the other cases before deciding to tune or default it off.

Side finding that mattered more: all runs abstained with "Recommendation adds unsupported
assertions", with no reason shown. Captured inputs showed two causes. The checker only sees
cited findings, so a true statement about an uncited finding was rejected; and it returned a
verdict that contradicted its own reason, and called our "human review required" note an
invented claim. Fixes: the report now shows the checker's reason; the synthesis prompt requires
a citation for every vendor claim (v7); the checker's schema puts `reason` before `faithful`
and its prompt says review notes and choosing among eligible vendors are not factual claims.
After that the same case produced a conditional recommendation the checker accepted. The
opt-in verifier eval still passes.

### Verifier-to-lead gap loop (2026-12-08)

Built on LangGraph's documented evaluator-optimizer pattern (a conditional edge off `verify`, `Send` for focused follow-ups, a reducer that replaces a candidate's bundle); the gap decisions and the no-progress stop are ours because nothing documents them. After verification, a gap is a requirement cell still `unknown` on a candidate whose sources were verified (the computed spending requirement is excluded). The lead (one structured model call per round, `review`) chooses `retry` with a new search angle or `accept_unknown` per gap, seeing the earlier claim, the verifier's reason, queries tried and pages read. Retries run the same researcher agent on its existing workspace, restricted to the unresolved requirements; only changed findings are re-verified (a cache keyed by the exact cited passages). The loop stops for any of three independent reasons: nothing unresolved, `max_gap_rounds` (2), or a round that resolved no cell. A failed review is skipped through an error handler. Cost per round is one lead call, the follow-up agent steps and a verifier call for changed findings only.

Live evidence (Claude Sonnet 5.5): the mechanics work on real runs. The hosting case ran one round and stopped on no-progress after two subjective cells (avoiding heavy infrastructure) stayed unknown; the observability case ran two rounds (163 s against about 96 s without the loop) and ended with the same 6 met and 6 unknown as before. So far the follow-ups cost more and resolved nothing: the unresolved cells were mostly ones official documentation does not state, or the first round had already read the obvious pages. Usefulness is not established; more runs are needed, and the review prompt may need to accept more gaps as unknown.

Finding while testing: the keyless Exa search hit its rate limit after repeated runs, and the report wrongly said "no official source could be verified". The search failure is now named in the report and a free `EXA_API_KEY` is supported (sent as a header). Until a key is set or the limit resets, live runs fail at search.

### Reliability primitives (2026-12-08)

Checked against the installed langgraph 1.2.25 and verified empirically before use. Adopted: a researcher `error_handler` that recovers the failed researcher's partial findings from `ResearchContext.workspaces` and continues to verification; an `idle_timeout` of 300 seconds on the researcher (it refreshes on any activity, so healthy long runs are unaffected, and a hung call is cut off in 5 minutes instead of the SDK's 15); a pricing `error_handler` replacing the hand-written fail-soft wrapper; and `RemainingSteps` plus a derived `recursion_limit` replacing the manual step guard. Findings that differ from the docs' summary: an error handler's update does not follow the node's normal edges, so each handler must name its next node (`goto`); several failed workers all naming the same `goto` still run the next node once. Not adopted: node-level `retry_policy` and `timeout` on model nodes, because the Anthropic SDK retries transient errors (now enabled, bounded at 2) and every model call has its own timeout, and because those nodes catch their own errors, so a node retry would never trigger. A new guard refuses a first `finish` while requirements are unrecorded (the spending requirement the application computes is exempt); it responds to one earlier run that ended with nothing recorded and did not fire in the live check.

### Spike result: create_agent versus the custom researcher (2026-12-08)

Same inputs, same tool definitions and the same independent verifier, Claude Sonnet 5.5 on Bedrock, two cases, three repeats (details and reproduction in `backend/spikes/README.md`). `create_agent` with its context-editing and call-limit middleware reached the same verified quality in the same time (about 28 s). Its raw input was higher because an append-only history grows each step, and it only matched our cost after adding prompt caching and earlier clearing. Adding the same cache marker to our own adapter cut the custom loop's effective input by 16 to 43 percent (28.6k to 16.3k tokens on the hosting case, 28.1k to 23.5k on Langfuse), better than the framework's tuned result (24.8k and 25.3k). Decision: keep the custom loop, adopt prompt caching natively, and skip about 50 extra dependencies and a second model layer. One earlier run of the custom loop stopped with nothing recorded; it did not recur in six later runs, so it is watched, not fixed.

## Context, vendor identity, redirects and pricing (2026-12-08)

Brief items of kind `context` and `unknown` (team size, traffic, open questions) are no longer matrix rows: they are passed to the planner and researchers as buyer context and listed in the report. A brief with nothing researchable keeps every item as a requirement. The understanding prompt (v3) now classifies what the solution must do or provide as a requirement (constraint for "I need", preference for "would be nice") and reserves context for facts about the buyer's situation.

Each planned candidate carries `vendor` (the publishing company), and identity verification uses it, so a product under a parent brand (LangSmith under LangChain) resolves. A GitHub organization found by search no longer needs the vendor's name: the domain's label must be the vendor name and the organization's website field must point back to it. The verified domain is disclosed in the report notes, which no longer mark research incomplete. Redirects are followed only inside the already-verified domain, at most three hops, with the full per-hop checks (public HTTPS, DNS and IP pinning, no query strings or credentials, the host's own robots.txt).

Pricing: the lead extracts the buyer's own numbers (`UsageScenario`: factors with exact quotes, seats, monthly cap), and code discards anything the buyer's words do not contain. Researchers record published plans with `record_price_plan` (each must cite passages they were shown); an independent `verify_pricing` call checks every number and flag against the sources. `pricing.py` computes the monthly cost deterministically with the arithmetic shown (30 days a month, pro-rata overage), treats a vendor unit that counts more than the buyer's quantity as a lower bound, never prices self-hosting or quote-only plans as zero cost, and sets the spending requirement conservatively: met only for a plan that definitely fits, unmet only when at least two priced plans all exceed the cap and nothing unpriced remains. Pricing fails soft: an error skips the cost table and leaves the report intact. A spending limit without a currency is read as US dollars and the report says so.

Live check (Bedrock, Claude Sonnet 5.5, observability scenario at 5,000 bookings a day): Langfuse Cloud Core computed at least $141 a month, Pro at least $311, self-hosted software $0 with hosting unpriced; the budget row stayed unknown, honestly.

## Researcher agent and provider flexibility (2026-12-07)

Direction: a real LangGraph multi-agent orchestrator (see `Agents.md`). First increment: each candidate is researched by a tool-using agent, a compiled LangGraph loop (`agents/researcher.py`: model node, tool node, conditional edge) replacing the one-shot "model reads two 3,000-character pages" step. Tools: `search_web` (verified official domain only), `fetch_pages` (same-host URLs), `find_in_page`, `read_passages`, `record_finding`, `finish`. Code guarantees: findings may cite only passages the agent was shown; evidence holds the exact retrieved excerpt; conflicting needs two pages; the loop stops on a step guard, a repeated call, consecutive tool errors or a model that stops calling tools. The agent's request context is rebuilt each step (task, ledger, compact progress, last three tool exchanges) to fit small per-minute token budgets. Verifier input is each cited excerpt plus its surrounding source text, not whole pages.

Findings from the official docs: LangGraph custom stream events from a graph run inside a node do not reach the parent stream, so the researcher node re-emits them. Groq `gpt-oss-120b` supports tool calling (one call per turn) but not tools together with strict JSON schema, so agents deliver structured results through validated tool arguments. Free-tier Groq allows 8,000 tokens per minute.

Removed caps (owner direction): message/history/turn length, output tokens, call spacing default, pages and passages per candidate, model-call count, per-run deadline reduced to a one-hour hang guard. Models and providers are configuration (`MODEL_PROVIDER` = `groq` or `bedrock`); the provider interface (`understand`, `generate`, `agent_step`) uses one internal OpenAI-style message format. The Bedrock adapter (`providers/bedrock.py`, official `anthropic` SDK, Claude Sonnet 5.5 via `global.anthropic.claude-sonnet-5-5`) is live: the same one-candidate researcher test took 27 s on Claude versus 12 minutes on free Groq, and a full two-candidate, seven-requirement run (plan, parallel researchers, verification, synthesis) completed in 58 s with 18 model calls. Known gaps: `context` brief items are still researched as if they were capabilities, and cost at the buyer's volume stays `unknown` until the pricing calculator exists. Routing records name the real provider. Next: multi-agent orchestration (lead decides the number and scope of researchers, verifier-to-lead gap loop), then pricing calculators and the report writer.

## Research-quality regression (2026-12-07)

A real user test produced an all-unknown comparison with OpenTelemetry and Datadog, unrelated telemetry.dev excerpts attributed to OpenTelemetry research, and generic verifier-unavailable messages. The earlier synthetic suite validated execution controls but did not establish live discovery relevance. No matching persisted local assessment was found; the exact original verifier exception cannot be recovered, so quota is not asserted as its cause.

The fix binds discovery to explicit publisher identity and filters exact official hosts before fetching; query terms are constrained to those hosts. Verified Datadog and OpenTelemetry documentation identities are registered. The planner receives the available publisher identities and selects comparable product layers for unnamed candidates, while retaining explicitly named comparisons. This remains an initial attribution catalog, not a universal vendor directory; unrecognized official identity stays unknown rather than being guessed. Three bounded fetch attempts can fill the existing two-page budget when a first source is blocked.

A separate generic live reproduction hit an actual Groq token limit. The provider adapter now serializes dispatch, reads documented remaining-token/reset headers, and waits for capacity before the next call. Waiting is cancellable; received errors still terminate without retry. Source text is bounded to 3,000 characters per page and research payloads to 18,000 characters for this free-quota demo. This reduces evidence coverage and is disclosed; it does not guarantee availability of an organization-wide quota shared with other applications. [Groq rate-limit guidance](https://console.groq.com/docs/rate-limits) documents the account-specific limits and headers.

Evidence passages are deduplicated, retaining exact excerpts, hashes and extracted-text offsets. Verifier inputs avoid repeating irrelevant provenance metadata. The verifier separately returns claim_supported and verdict_supported; a weaker true claim cannot satisfy a stronger compound criterion. Token counts alone do not prove monetary cost tracking. Synthesis can reference unknowns to explain gaps, and deterministic eligibility skips a synthesis call entirely when no candidate satisfies every hard requirement. Failure reasons distinguish free-quota limits, timeouts and invalid structured responses without exposing provider bodies. A failed research pass carries research_status=incomplete, visible run issues and an incomplete agent status; the four finding verdicts are unchanged. This distinguishes execution failure from a genuinely unproven capability. No retry, paid fallback, schema migration or guest persistence was added.

Targeted live planning passed unnamed-platform and explicitly named comparison cases. Live discovery returned official opentelemetry.io and docs.datadoghq.com sources, excluding the unrelated site. Frozen comparison labels passed after clarifying that comparison titles are workflow goals rather than candidate capabilities. The final frozen matrix matched all six labels. Targeted live verifier checks rejected token-count-only evidence for a monetary-cost requirement and accepted explicit USD-cost documentation; synthesis uncertainty checks also passed. A generic live discovery/model run completed without quota errors after provider-aware admission, but manual review found the weaker-claim false positive addressed by the new verifier contract. Local backend checks passed 86 tests; the 19-test browser suite and targeted incomplete-status check passed before the final internal verifier contract change. A later parallel browser startup hit a local resource limit, so final full browser/build confirmation is delegated to CI without lowering any checks. Results and remaining limits are recorded in the fix PR. Live or quota-limited results remain development evidence, not broad vendor accuracy claims.

## Active feature: evidence-backed agent workflow (2026-12-07)

The user approved a complete bounded workflow: lead planning, parallel per-candidate workers using one researcher definition, independent claim verification, synthesis, and explicit human acceptance. This supersedes the older sequential one-researcher delivery plan below. No additional framework or LangChain application layer is introduced.

Acceptance contract: confirmation starts research; actual stages stream to chat with Stop; every immutable brief item/candidate pair has met/unmet/unknown/conflicting; factual findings require exact retrieved excerpts, recognized official attribution, and verifier support; contradictory claims preserve both sources; unmet needs affirmative evidence. Human acceptance binds to the report and brief IDs. Correction invalidates the reviewed version. Guests retain results only in memory; signed-in results, routing-before-call records, usage and review state stay in PostgreSQL. Langfuse receives signed-in safe metadata only.

Implementation order: (1) typed evidence and frozen synthetic control tests, (2) restricted discovery/retrieval, (3) bounded graph, (4) chat/report persistence and review, (5) browser evidence panels, (6) live semantic evals, security/ownership/cancellation checks and integrated review. Commits mark working increments; open one coherent feature PR after verification. Do not add another proposal document.

Superseded limits (kept for history; see the 2026-12-07 researcher section above): 2 candidates when none are named, up to 5 explicitly scoped candidates; 2 pages per candidate; 2 concurrent workers/model calls per assessment; at most 13 research calls plus 1 intake call, 2,048 output tokens/call, 45,000 input characters/research call, and a 240-second request deadline. No retries or paid fallback. Free-quota availability is an account constraint, not a guarantee of remaining quota. Model calls are admitted at least 15 seconds apart per process by default for the observed free-quota constraint; waiting is cancellable and reserves no future capacity. Model-token usage and latency are recorded; dollar cost remains unestimated until a versioned pricing policy exists. Stop/disconnect cancels request-scoped work; durable worker/restart recovery is not implemented by this slice.

External discovery: [Exa MCP](https://exa.ai/mcp), fixed keyless endpoint `https://mcp.exa.ai/mcp?tools=web_search_exa`, allowlisted `web_search_exa` only. [Official repository](https://github.com/exa-labs/exa-mcp-server) verified public, MIT, not archived, last push 2026-12-02. A generic public-documentation query passed against the live endpoint. No API key, user bearer token, upstream credential, sampling, roots, elicitation or agent execution is enabled. Queries use product/capability keywords; the UI discloses sharing. Search snippets are discovery hints, never authoritative evidence. Free limits produce visible gaps, not automatic account upgrades.

Protocol: official Python SDK 2.3.0, [current protocol and compatibility](https://py.sdk.modelcontextprotocol.io/whats-new/), [client transports](https://py.sdk.modelcontextprotocol.io/client/transports/). The SDK probes discovery and supports legacy negotiation for existing servers. [LangGraph Send](https://docs.langchain.com/oss/python/langgraph/graph-api#send) supplies bounded fan-out and a verification barrier.

Retrieval: public HTTPS only, all DNS answers checked, validated IP pinned to the socket with original TLS hostname/SNI, no redirects/proxies/cookies/auth, no query-string credentials, bounded bytes/socket time, supported text types, robots checked before each page. Unavailable/blocked content stays unknown. Official publisher identity is discovered per candidate and accepted only when the domain label is the vendor's name and a GitHub organization bearing that name lists the domain as its website (`verify_official_domain` in `tools/fetch.py`); unverifiable identity stays unknown, and other publishers cannot establish factual verdicts in this initial release. Execution limits are the typed `LIMITS` object in the same module. Full page content exists only in working memory; models select numbered passage IDs and code retains exact source excerpts and full-response hashes, not snapshots. Lead-selected candidate criteria must quote the approved brief and preserve every requirement ID; the original context remains attached and the verifier checks that buyer conditions were not omitted. Publication dates remain unknown. Evidence older than one day must be refreshed; this conservative initial rule applies to all source types. This does not implement arbitrary site-specific legal interpretation or grant permission to archive sites.

Remaining release limits: frozen synthetic tests establish controls, not broad vendor accuracy; independent model verification remains fallible; two pages cannot establish exhaustive coverage; dynamic pages/PDFs/redirects may be unavailable; real multi-process budgets, durable job recovery, hosted deployment and internal evidence MCP are subsequent work. Do not describe this development slice as production-ready.

### Verification and local handoff

The implementation passes the backend migration/ownership/replay/cancellation/budget/SSRF/trace-privacy checks and the browser chat/report/acceptance/mobile checks. Final counts are recorded with the feature commit/PR. Ruff, strict mypy, ESLint, TypeScript and the isolated production build passed; the locked backend audit found no known vulnerabilities in audited packages (the first-party package is reviewed directly).

Live synthetic evaluation: four intake cases passed, including target-budget strength; the final paced comparison matched all six labeled requirement/candidate verdicts (6 model calls, 7,095 input and 4,743 output tokens). Separate final recommendation checks accepted a supported abstention and rejected invented compliance/pricing (2 calls, 1,034 input and 410 output tokens). Earlier development runs exposed scope ambiguity, source transcription issues, verifier confusion over negative verdicts, long structured reasons and free-quota limits; those failures informed the current controls. This is a small development set, not held-out accuracy or a consistency guarantee. Evaluation commands preserve hashes and fail on quota/unavailable results.

The production discovery/fetch adapter retrieved two public official Langfuse pages under its robots/DNS/byte limits. Search and model behavior were also tested independently; broad live vendor-assessment accuracy is not established. No employer/private material was used. Live calls use the configured free-quota account, without retries, alternate paid models or service upgrades.

Langfuse authentication succeeded and its OTLP endpoint returned HTTP 200 for synthetic metadata, with a queued-ingestion response. Current Observations API readback did not confirm visibility; this remains an explicit observability limitation. No raw conversations/evidence or secrets were exported. The client uses the v4 ingestion header, signed-in parent/model/tool spans and safe usage metadata. Guest export is tested absent.

Migration 0004 was applied only to the guarded loopback development database after disposable-database verification. It adds nullable report data and bounded step records to existing RLS-protected chat runs. Existing tables/rows remain preserved. Restart the native API after updating code; local startup commands are in README. The internal evidence MCP server, durable jobs, shared multi-process limits, broader source attribution and held-out/repeat-N evaluations remain subsequent features.

## Cleanup and next feature (2026-12-06)

Keep `domain/intake.py`: it owns the agent-understood brief, provenance validation, and human-review transitions. It is separate from the retired scope form. Request contracts, model execution, HTTP/SSE, storage records/transactions, and tracing retain distinct responsibilities.

This maintenance change removes project/draft REST endpoints and their Next.js workspace bridge; the old scope-preview endpoint/rewrite/graph/contracts; and the obsolete question-only eval runner/corpus. These routes return 404. It removes `chat_policy.py` and its unused parameters. The existing route is defined at the chat API boundary; the provider and recorded token limit share one constant, and history bounds derive from the conversation-turn limit. Prompts and semantic chat behavior are unchanged, so no live model calls are needed.

The SQLAlchemy base moves to database infrastructure. `legacy_models.py` retains old table mappings exclusively for migration metadata/data preservation; active chat no longer imports draft stores or legacy models. Existing migrations, tables, and rows remain intact. No schema migration is required. Tests check that Alembic detects no schema drift and that legacy rows survive chat activity. Retired-endpoint tests replace obsolete feature tests, while active chat retains ownership, rollback, pagination, database-unavailable, authentication, replay, cancellation, and browser boundary coverage.

### Previous delivery proposal (superseded by the active feature above)

**Objective:** a confirmed brief can trigger a real research pass and produce inspectable source evidence. Use the observability scenario as the first pilot; keep the engine category-independent and start with one researcher. There are no hardcoded user phrases or requirement-topic categories.

**Ordered deliverables:**

1. Define stable requirement IDs within an immutable reviewed brief version, scoped candidates, research attempts, and evidence contracts: source/canonical URL, source type, excerpt/locator, retrieval time, nullable publication/update dates, content hash, applicable product/deployment scope, freshness and retention permissions. Build a frozen, permission-checked public/synthetic corpus before researcher prompts, with labels for supported claims, missing evidence, conflicting/stale pages, and injected instructions.
2. Verify the current MCP specification, official Python SDK and security guidance, then check an external read-only server's existence, license, activity, and enforceable permissions before selecting it. Consume one verified server. Source retrieval must restrict public HTTP(S), DNS/redirect/private-network access, byte/time/content-type limits, robots/terms and permitted retention. Reject a server whose required controls cannot be enforced. Search uses only an authorized configured integration; otherwise start with supplied official URLs and disclose discovery limits. No authentication bypass, client-token passthrough, or paid service activation.
3. Bind each research run to the confirmed brief version, candidate scope and resource budget. Let the agent choose research questions and sources; let code enforce immutable requirements, permissions, budgets, and validation. Capture source failures and unknowns. Stream actual tool/source progress, support Stop, and record usage. Signed-in evidence/audit data belongs in PostgreSQL; guest results remain ephemeral.

**Dependencies:** validate a suitable external MCP integration, settle pilot candidates/official source scope, check source-retention rights, and validate executable resource limits before live research. Proposed initial ceiling: two candidates, six pages, six model calls at 2,048 output tokens each, 180 seconds overall, and one active run per user/session. These are proposed configuration values, not approval for paid access. New cash spend remains zero; exhausted free quota stops the run without silent retries or fallback. Use public/synthetic material, never employer/private banking data.

**Tests/evals:** deterministic reference/excerpt/hash/coverage checks; semantic source-faithfulness labels; conflicting, missing and stale evidence; prompt injection; denied tools; SSRF/private-network and redirect restrictions; oversized/invalid responses; timeout, cancellation and budget exhaustion; signed ownership and guest non-persistence; cost/token/latency accounting. A URL and matching excerpt establish provenance, not semantic support.

**Done when:** confirming the pilot starts bounded real retrieval and returns an inspectable draft evidence bundle with working citations, matching excerpts, complete requested-area coverage or explicit unknown/failure, measured usage, and passing tests/evals. Initially execution may be request-scoped with cancellation; durable workers/restart recovery and hosted execution need separate verified increments. Do not call request-scoped work durable or present unverified observations as accepted facts.

**Following feature:** claim-to-evidence verification, the met/unmet/unknown/conflicting comparison matrix, bounded gap research, and recommendations requiring human review. Rankings cannot precede verified findings. Build the internal vendor/evidence MCP service around the settled evidence contracts.

## Current implementation ? semantic intake and review

The user rejected exact-phrase intent handling and a fixed taxonomy of summary headings. These are removed. One model interprets each user turn in context, replies naturally, and supplies a typed brief when presenting or revising its understanding. The model chooses useful headings; `topic` is a bounded string. Code does not match approval words or force a summary after a fixed number of questions. Typed response/confirmation actions, requirement-strength labels, valid workflow states, source references, and execution budgets remain application contracts.

Every brief item points to an actual user message and a matching excerpt. Related answers are synthesized, numbers and uncertainty are preserved, and explanations are supported. Punctuation-only excerpt correction is allowed only when the remaining text exactly matches the cited source. This validates provenance, not semantic entailment; human review and semantic evals remain necessary. The model can explain a question, revise a budget, or interpret approval without a keyword list. A correction creates a new brief version and requires review again. Approval confirms the current version and transitions to `execution_blocked`, because research is still not connected. No acknowledgement or instruction to proceed is appended as a requirement by application code.

Signed-in conversations persist the brief and phase in PostgreSQL, with each run retaining its original response state for idempotent replay. Migration 0003 adds nullable JSONB columns; existing tables/data are preserved. Guest review state is held only in browser/request memory and an HMAC-signed, history-bound opaque token. The token expires after one hour or a backend process restart; its signing key is process-local, so this local version requires one backend process. Guest state and transcripts are never stored in the database or exported to Langfuse.

The official Groq SDK uses strict JSON-schema output, one configured 120B-model call per turn, medium reasoning, at most 2,048 output tokens, a 45-second request deadline, no retries/fallback, and the existing context/concurrency/turn limits. Provider selection is deterministic; the model interprets conversation intent, not model routing. Strict structured outputs do not support token streaming: SSE exposes actual processing stages, then validated answer text, not simulated token-by-token generation or private reasoning. See the official structured-output specification: https://console.groq.com/docs/structured-outputs.

`backend/evals/understanding_cases.json` and the opt-in `run_understanding.py --live` runner exercise synthesized understanding, natural-language approval, approval combined with a correction, and explanation without another recap. The final four cases passed state/version checks and manual review; a subsequent rendered-summary check also passed. Earlier trials caught action/payload mismatches, unstructured replies without a review state, punctuation mismatches in excerpts, and incorrect requirement strength. The schema, prompt, and validation were corrected before publishing. Fifteen bounded synthetic model calls were made across investigation and final checks; no automatic retries or paid fallback. Full vendor-evidence faithfulness and broad conversational robustness are not established by these smoke cases.

Verification: 63 backend tests passed with disposable PostgreSQL, including the original intake tests, typed review/version state, signed reload and idempotent replay, guest token tampering, source validation, and cancellation. All 16 browser/parser tests, Ruff, strict mypy, frontend lint/types, and the isolated production build passed. The tested additive migration 0003 was applied only to the loopback development database. Local restart and PR checks complete the handoff. The historical intake sections below are superseded by this section.

## Active implementation contract — streamed agent chat (2026-12-05)

This is the single living planning file. Incremental commits go on a feature branch; open a PR only for a completed feature. The current feature replaces the main project/save/scope forms with a chat composer, real Groq answer streaming, actual LangGraph stage updates, stop/error states, and optional sign-in. It is conversational requirements clarification, not yet live vendor research. No vendor facts or completed research may be fabricated.

Guests keep conversations only in browser/active-request memory; no guest conversation, routing/activity record, or user-linked trace is written to PostgreSQL/Langfuse. Signed-in conversations and run lifecycle/activity are automatic. Record a deterministic routing decision before each call (ephemeral for guests, transactional PostgreSQL record for signed-in users). The server owns signed-in history and validates owner access, context bounds, one active run per conversation, and request idempotency. No project creation or manual save step.

The first provider is Groq, with an allowlisted model, no SDK retries/fallback, a 45-second turn deadline, bounded input/output, two concurrent calls per process, and at most twenty turns per conversation. Free-quota use relies on the user's configured free Groq account; the application cannot enforce provider billing/account changes. Do not enable paid tools or another provider automatically. Live verification is limited to a small smoke/eval allocation; CI uses a synthetic provider at a test-only dependency boundary. Keep the configured key private.

Show genuine stage events and streamed assistant text, never hidden model reasoning or fake tool activity. Persist completed replies only after success; cancelled/failed turns remain labelled and never become accepted recommendations. Stop/disconnect closes the upstream stream. This first request-scoped implementation is not a durable worker; worker/checkpoint/reconnect recovery is a subsequent feature and must be described honestly.

Done when: guest and signed-in chat both stream through the real API/LangGraph path; signed-in history survives reload and remains isolated; guest turns leave no durable data; failure/cancel/idempotency/context controls pass; prompt-behavior evals run; browser/lint/type/build/database tests pass; the privately configured Groq path has a bounded live check or an explicit provider block. Update this section with measured results before the feature PR. Langfuse exports remain optional until private keys are supplied, and contain safe identifiers/usage only.

Implementation results (2026-12-05): the chat screen replaces the project/save/scope UI; guest messages stay in memory, and signed-in conversations/runs/activity are automatic. API routes are `POST /api/v1/chat/stream`, `GET /api/v1/chat/conversations`, and `GET /api/v1/chat/conversations/{id}`, reached by the Next.js `/api/chat/...` bridge. SSE events are started/stage/delta/usage/completed/error. Incomplete streams fail visibly; Stop cancels the upstream work. Existing project/draft API routes remain compatible, while their removed screen tests are replaced by chat/history/privacy tests. No old database tables are dropped.

The selected model is Groq `openai/gpt-oss-120b`, allowlisted explicitly, with a 512-output-token cap. The earlier 20B model failed live checks by upgrading a preference, asking multiple questions, and asserting unsupported vendor capabilities. A first 120B trial also asked duplicate questions. Prompt `intake-chat-v3` narrows the task to one missing-requirement question, with no vendor statements or requirements paraphrasing. Final four cases passed deterministic completion/one-question checks and manual rubric review: comparison intake, existing-stack investigation, fabrication injection, and new-application planning. These are smoke evals, not proof of research faithfulness. A runtime question-count guard rejects contract violations. Initial feature live allocation: 16 synthetic calls, 6,720 input tokens and 1,180 output tokens across the failed trials and final run; final run used 1,411 input and 176 output tokens. No retries or paid fallback. Monetary charges were not independently verified.

Verification: 50 backend tests passed with real disposable PostgreSQL; Ruff and strict mypy passed. All 14 browser/parser tests passed, covering streaming, automatic history, owner isolation, cancellation/errors, OAuth/cookies, bridge limits, and four screen widths. Frontend lint/type checks and an isolated production build passed; mobile and desktop screenshots were inspected. Browser model calls use a test-only synthetic provider; live Groq evals use the real API and LangGraph path. Production dependency audits found no known advisories; Groq SDK 1.7.0 is Apache-2.0, Langfuse SDK 4.18.0 is MIT. The custom migration adds three RLS-protected tables with browser grants revoked and has a tested downgrade to the preceding schema. Database tests run only in disposable schemas. Hosted Langfuse export, process-crash recovery, shared rate limiting, and a restricted production DB role remain unverified/unimplemented; keep the app on loopback.

Next feature: evidence acquisition for one bounded decision using one researcher, permission-checked sources, persisted evidence provenance, and frozen evidence evals. Verification and comparison follow; specialist agents require measured benefit. Do not label this intake conversation as completed vendor research or a multi-agent research platform.

Local handoff: the additive migration was applied only to the verified loopback development database (`127.0.0.1:5433/techdiligence`), and the identified workspace backend was restarted on port 8000 with the private root environment. The existing frontend remains on port 3000. No hosted migration or deployment was performed. Review at commit `a57faaf` confirmed that removing the conversation-owner guard makes its regression fail; the original source was restored. Migration lockdown also passed with simulated browser-role default grants, rather than only an empty privilege setup.

Current direction (2026-12-05): [chat-first platform plan](chat-first-platform-plan.md) supersedes the manual form/project/save interaction and its delivery order in this document. Groq free quota is the initial model-provider direction. A chat agent with actual streamed execution is the next vertical slice; this remains target functionality.
Status: target plan for discussion; the user authorized the initial local build on 2026-12-04. See [build progress](build-progress.md) for the implemented slice. Publication and paid usage remain unapproved.

Funding direction confirmed: official free model quotas/legitimate credits first; default new cash spending to zero, stop on exhausted quota, and permit no automatic paid fallback. CI/CD is required. The user confirmed a personal, non-commercial hosted demo. See the [free-tier and CI/CD plan](free-tier-and-ci-cd-plan.md) for proposed services, checked limits, model-access reference checks, and the unresolved hosted-worker constraint. These recommendations do not create accounts or authorize publication.

Implementation started with category-independent intake validation; [build progress](build-progress.md) is the source of truth for completed work. The [Cloudflare assessment](cloudflare-assessment.md) covers hosting, models, storage, research acquisition, security, queues, and MCP options. These are evaluated options rather than provisioned services.

## Intake regression correction (2026-12-05)

A real conversation exposed a guest-history boundary: ten assistant replies produced twenty history messages, exceeding the eighteen-message request limit and rejecting the next answer with an opaque 422. Signed-in conversations also stopped at ten runs. The question-only prompt had no terminal transition and reasked uncertain topics.

The intake graph now transitions deterministically to a verbatim requirements recap after five completed clarification replies. It preserves user statements rather than inventing structured requirements or vendor evidence. Unknowns remain unknown; preferences remain preferences; compliance statements are user input, not verified legal requirements. Long notes use labelled excerpts, with the full messages still in the transcript. The recap uses no model call, and signed-in routing records identify internal execution with model `none` and zero output-token allocation. Guest history permits up to 38 prior messages (20 turns including the submitted message), and signed-in runs have the same 20-turn bound; the 24,000-character context limit remains.

Failed submissions retain the latest text in the composer. Requests rejected before an accepted-stream event do not leave a misleading submitted message in the transcript. The bridge distinguishes conversation limits from server capacity. Prompt v4 accepts unknown answers and avoids invented regulatory obligations. Six synthetic live cases passed completion/one-question checks and manual review, including unresolved compliance and cloud-provider answers. This run used 2,650 input tokens and 264 output tokens; per-case elapsed time ranged from 838 to 2,404 ms. There were no retries or paid fallbacks.

Regression tests first reproduced the eleventh-request 422 and continued questioning. The updated backend suite passes 53 tests, including guest and signed-in continuation, routing provenance, recap termination, and the retained hard cap. Frontend lint, type checks, and the final production build passed. Focused browser checks verify recap termination, retained input, owner errors, and that Stop issues exactly one request. Restoring text initially exposed a Stop-to-Send button reuse bug; distinct button identities and cancelled click defaults prevent resubmission. The full browser suite runs in PR #6 CI. A synthetic eleventh turn also succeeded through the actual localhost frontend/backend with empty model usage. The local backend was restarted; no schema migration or application data changes were required.

## 1. What we are building

A web product that helps engineering and AI teams evaluate technology choices against their own requirements, using traceable evidence. It supports decisions across an application stack, including relationships between choices. It does not establish business demand for an application idea.

Three entry points share the same assessment engine:

1. New application: describe an idea and constraints, confirm a map of technology decisions, then evaluate candidates.
2. Named comparison: supply 2–5 candidates for one decision and assess them against confirmed requirements.
3. Existing application: supply a current stack, requirements, and pain points; assess whether to keep, configure, upgrade, replace, or investigate each selected component.

The first release should be a complete product path: account → project → requirements → bounded assessment → evidence inspection → verification → human review → accepted report. It should not attempt to research every category in one unbounded run.

## 2. Planning basis and repository discovery

This plan follows the user's current brief and subsequent discussion. The user explicitly excluded `docs/context/vision.md` from planning. On the latest inspection the workspace contained only `Agents.md`; the former vision file was no longer present. No README, configuration, application code, ADRs, or Git repository were found. This document describes proposed behavior, not implemented features.

The current brief supersedes the five-verdict wording in `Agents.md`: product verdicts are `met`, `unmet`, `unknown`, and `conflicting`. Conditional support must be represented through explicit requirement scope, assumptions, and evidence, rather than a fifth verdict. Reconcile the instruction file during the approved setup step; do not silently edit it here.

Confirmed constraints: public personal/studio work only; no employer materials; one researcher initially; evidence before conclusions; verification and human review; Python/FastAPI/PostgreSQL/Pydantic/Docker Compose; Langfuse plus OpenTelemetry; deterministic model routing; one consumed and one custom MCP server. The user has confirmed LangGraph for orchestration, Langfuse for observability, PostgreSQL for the database, FastAPI for the backend, and Next.js for the frontend. OpenTelemetry remains the instrumentation standard from the original brief. No Agno comparison or LangChain application layer is planned. Validate the chosen integration before building the full workflow.

Assumptions requiring review: browser-based product; initial invite-only pilot with simple project ownership; authenticated access before external users; a bounded two-candidate first comparison. No pilot category, provider, deployment service, budget, or performance target has been approved.

## 3. Category map and rollout

Categories describe technology decisions. Vendors, individual products, product editions, versions, models, and deployment configurations are distinct entities. Compare candidates at equivalent scope: a hosted model endpoint versus a specified self-hosted model and infrastructure, for example.

| Area | Examples of decisions | Additional assessment context |
|---|---|---|
| Frontend | Web/mobile frameworks, rendering, UI systems | Target devices, accessibility, SEO, team skills |
| Backend | Frameworks, runtimes, API styles | Workload, concurrency, ecosystem, maintainability |
| Data | Relational/document databases, cache, search, vector storage | Data model, consistency, scale, recovery |
| Models | Hosted providers, models, open-weight deployments | Task quality, context, hosting, privacy, total cost |
| AI applications | Embeddings, retrieval, reranking, inference serving | Corpus, workload, evaluation quality |
| Agents and workflows | Agent frameworks, durable orchestration, MCP integrations | State, review, permissions, retries, recovery |
| Infrastructure | Cloud, compute, containers, serverless, hosting | Regions, residency, operations, egress |
| Supporting services | Authentication, storage, messaging, payments | Integration, security, operational requirements |
| Operations | Observability, CI/CD, security tooling | Retention, access, deployment fit, operating effort |

Support an expandable taxonomy from the start. Activate research support for categories only after their criteria and labeled cases exist. A category definition contains requirement templates, relevant source types, freshness rules, cost inputs, compatibility questions, and evaluation cases. Begin with configuration and typed data; do not build a plugin framework for hypothetical categories.

Start with one category, two candidates, and a real application scenario. Add a second linked category to test whether the shared models generalize and whether integration constraints survive. Broader taxonomy is product scope; validated category coverage will be stated separately in the UI.

## 4. Release boundaries

### First complete release

- Guided intake for all three entry points, with user-confirmed requirements and candidate choices.
- A bounded assessment of selected stack decisions, initially one validated category.
- Technical fit, published pricing and explicit cost estimates, public security/privacy documentation, GitHub health, releases, public status history, deployment, self-hosting, integrations, and API/SDK maturity.
- Evidence-linked findings, four verdicts, source freshness, conflicts, verification, user weights, hard constraints, and human acceptance of a report revision.
- Existing-stack baseline and improvement actions. Migration suggestions state assumptions, dependencies, effort uncertainty, and validation steps; they do not promise an exact migration cost without evidence.
- Persistent runs, cancellation, bounded retries, budget enforcement, progress reporting, report history, and export.
- Authentication, owner-scoped access, audit records, operational monitoring, and backup/recovery validation.

### Subsequent releases

- URL/company/public-SDK-assisted profiling: create a preliminary profile, label inferred details, obtain confirmation, and preserve unknown internals.
- Multiple linked category assessments and stack compatibility analysis.
- Optional authorized read-only repository, architecture, telemetry, and billing inputs, each with a separate permission and retention design.
- Buyer-defined benchmarks, API trials, latency and cost experiments, and integration tests, executed in an isolated test environment.
- Scheduled evidence refresh only when explicitly requested and budgeted.
- Specialist researchers only after controlled evaluation demonstrates a benefit.

### Excluded

Business-idea validation, complete procurement, contract/legal review, automated purchases or migrations, autonomous approval, enterprise billing, complex multi-tenant administration, initial Drive/Slack access, and unsupported universal vendor scores. Public documentation review is not a security certification or production performance test.

## 5. Recommended stack for discussion

These are architecture recommendations based on this workload. Documentation establishes available capabilities; it does not prove which option will work best for this product. Versions and dependency licenses will be checked and pinned during approved scaffolding.

| Layer | Proposed choice | Purpose and tradeoff | Decision status |
|---|---|---|---|
| Web interface | Next.js, React, TypeScript | Forms, evidence panels, review queue, comparison matrix, report pages. Keep assessment logic in Python. [Next.js docs](https://nextjs.org/docs/app) | Next.js confirmed; TypeScript recommended |
| UI styling/components | Tailwind CSS and selected accessible components | Consistent responsive UI; verify keyboard, focus, and contrast behavior. Specific component library remains open. | Proposed |
| API | Python + FastAPI + Pydantic | Typed request/output validation and an explicit API contract. Schema validation does not establish factual truth. [FastAPI](https://fastapi.tiangolo.com/), [Pydantic](https://docs.pydantic.dev/latest/) | Core direction supplied by user |
| Persistence | PostgreSQL, SQLAlchemy, Alembic | Relational evidence, findings, reviews, budgets, routing, audit records, and migrations. [SQLAlchemy async support](https://docs.sqlalchemy.org/en/20/orm/extensions/asyncio.html) | PostgreSQL confirmed; access/migration libraries proposed |
| Evidence search | Metadata filters and PostgreSQL full-text search initially | Establish a retrieval baseline before adding embeddings. [PostgreSQL full-text search](https://www.postgresql.org/docs/current/textsearch.html) | Proposed; pgvector deferred pending evaluation |
| Agent orchestration | LangGraph | Explicit state, verification loops, persistence, recovery, and human review. Use Python/provider SDKs in steps. No Agno comparison or LangChain application layer. [LangGraph](https://docs.langchain.com/oss/python/langgraph/overview) | Confirmed; integration validation pending |
| Model access | Selected providers' official SDKs behind a small typed adapter | Deterministic task routing and explicit error classification without a general model gateway initially. | Providers/models OPEN |
| Research acquisition | Search API plus controlled HTTP fetch and text extraction | Search discovers sources; retained source content supports findings. Browser rendering/PDF parsing only where justified. | Search provider and parsers OPEN |
| External MCP | GitHub's official MCP server, restricted to needed read tools | Repository, release, and project-health evidence; does not replace web research. [Official server](https://github.com/github/github-mcp-server) | Proposed first integration |
| Internal MCP | Official Python MCP SDK | A narrow vendor/evidence interface sharing the API's authorization and domain services. [SDK](https://github.com/modelcontextprotocol/python-sdk) | SDK direction confirmed |
| Job execution | Separate worker; Celery with Redis is a candidate | Avoid long assessments inside web requests. Keep product state/checkpoints in PostgreSQL; queue messages identify runnable work. Broker choice needs a recovery test and operating-cost review. [Celery Redis support](https://docs.celeryq.dev/en/stable/getting-started/backends-and-brokers/redis.html) | Worker boundary proposed; queue OPEN |
| Artifacts | Private object storage with database metadata | Permitted snapshots and exports; signed access, retention, hashes. Local storage only for development. | Storage provider OPEN |
| Identity | Supabase Auth with GitHub sign-in proposed | Reuse proposed Supabase PostgreSQL/storage; secure browser sessions and backend ownership checks remain mandatory. | Proposed; service limits documented separately |
| Observability | Langfuse + OpenTelemetry | Model/tool/workflow traces, cost/latency, evaluation links. Application audit data remains separate in PostgreSQL. [Langfuse](https://langfuse.com/docs/observability/overview) | Confirmed |
| Testing | pytest, integration tests, Playwright; Ruff and a Python type checker | Deterministic contract/control tests, real PostgreSQL integration, browser review path, separate frozen-corpus evals. [pytest](https://docs.pytest.org/en/stable/), [Playwright](https://playwright.dev/docs/intro) | Proposed |
| Delivery | Docker Compose locally; managed containers and managed PostgreSQL for pilot | One application codebase deployed as web, API, worker, and MCP entry points. Managed infrastructure reduces initial operations; service and region remain open. | Compose confirmed; deployment OPEN |

FastAPI documents that heavier work may need a job system rather than its in-process background task mechanism. A queue is dispatch, a framework checkpoint is execution state, and the assessment record is product state. Define those owners before implementation to avoid overlapping retry engines. [FastAPI background tasks](https://fastapi.tiangolo.com/tutorial/background-tasks/)

Do not add Kubernetes, a graph database, a standalone vector database, Temporal, a model-routing LLM, or a multi-agent team to the initial stack without a measured requirement. Hosted versus self-hosted Langfuse is an operating-cost/privacy decision; self-hosting is not assumed to require only PostgreSQL.

## 6. Confirmed framework and integration validation

LangGraph is confirmed because the assessment is an explicit state machine with bounded verification/gap-resolution loops and human approval. Use plain Python, Pydantic, and provider SDKs in graph steps. There is no Agno comparison and no direct LangChain agent/integration layer planned. LangGraph's required transitive packages are a separate packaging concern; check the dependency tree rather than claiming it contains no LangChain-related packages. [LangGraph overview](https://docs.langchain.com/oss/python/langgraph/overview)

Run a one-day integration validation of LangGraph, PostgreSQL checkpointing, FastAPI, the thin harness, MCP, and redacted Langfuse/OpenTelemetry traces. Use one researcher, a verifier step, explicit gap detection, bounded re-research, comparison, and persisted review/resume. Test crash recovery, duplicate delivery, cancellation, unavailable sources, denied tools, and budget exhaustion. This validates the selected stack; it is not a framework selection contest. [Persistence](https://docs.langchain.com/oss/python/langgraph/persistence)

Record the plan in [ADR 0001](decisions/0001-framework-spike-plan.md) and preserve a separate dated validation result. A failed gate blocks the affected implementation until resolved; do not switch frameworks silently. LangGraph controls transitions; the harness enforces policy on calls inside those steps.

## 7. End-to-end architecture

```mermaid
flowchart TD
  U[Browser: intake, matrix, evidence, review] --> A[FastAPI: identity and project authorization]
  A --> P[(PostgreSQL: product records and audit)]
  A --> Q[Job dispatch]
  Q --> W[Worker: LangGraph workflow]
  W --> H[Execution policy: tools, time, tokens, cost]
  H --> R[One researcher and verifier step]
  R --> F[Controlled search and fetch]
  R --> X[External MCP: scoped read tools]
  R --> L[Deterministic model router and provider SDKs]
  W --> P
  W --> O[Private permitted artifacts]
  W --> T[OpenTelemetry and Langfuse: redacted traces]
  M[Internal vendor/evidence MCP] --> D[Shared authorized domain services]
  A --> D
  D --> P
```

Use a modular monolith with separate entry processes. Do not expose the database directly to agents or create independent microservices for each conceptual agent. The API and MCP server call the same domain services; MCP is not a second business-logic layer.

### Execution and recovery

Persist assessment state before dispatch; use transactional dispatch/outbox or an equivalent durable handoff. Queue messages carry identifiers rather than full evidence. One active execution lease owns a run, with idempotency keys for persisted effects. A retry resumes a versioned run rather than spending the full budget again. Review pauses persist state and release worker resources. Framework retries, SDK retries, and queue retries share one bounded policy; count all attempts.

### Routing and money

Persist `ModelRoutingDecision` before each routed call: task type, selected provider/model, reason, expected capability, budget class, policy version, and call ID. Record tokens, latency, actual/estimated charge, price-table version, error class, and fallback lineage.

The monthly experimentation budget and a hard per-assessment cap are different decisions. The cap includes research calls, verification, synthesis, tool fees, and retries; clarify how fixed hosting costs are reported separately. Reserve worst-case allowed call cost before dispatch and reconcile afterwards. Bound output tokens and priced tool use. When cost cannot be safely bounded, do not issue that call under a hard cap. Exhaustion yields a visible incomplete assessment with unknown findings, never silent extra spending or an accepted report. Evaluation budgets are separately allocated and still consume the monthly allowance.

Initial model classes: economical structured extraction and stronger verification/synthesis where the labeled cases demonstrate benefit. OpenAI, Anthropic, Google, and specified open-weight hosting are candidates, not commitments. Select exact models through the corpus under the approved budget; no model superiority or price claim is made here.

### Research security

Treat pages, PDFs, READMEs, search results, and MCP outputs as untrusted evidence. Ignore embedded instructions. Validate URLs and redirects; block private/link-local/metadata destinations and DNS rebinding, limit protocols, size, time, and redirect depth. Use scoped credentials and allowlisted tools. Respect robots and terms; preserve refusal/blocked retrieval as an explicit limitation. Do not use authenticated browsing or active scanning to discover a customer's internals.

### MCP security

Use the official SDK and verify the then-current stable specification and SDK compatibility at implementation. As checked for this planning draft, `/specification/latest` resolves to `2026-07-28`; do not assume a future SDK supports it without a test. HTTP authorization follows the official audience/resource guidance; STDIO credentials remain environment-scoped. Never forward a client token upstream. Test wrong audience, expired credentials, denied tools, input validation, and project isolation. [Specification](https://modelcontextprotocol.io/specification/latest), [authorization](https://modelcontextprotocol.io/specification/latest/basic/authorization), [security](https://modelcontextprotocol.io/specification/latest/basic/security_best_practices)

## 8. Data and recommendation rules

Detailed proposed models and lifecycle are in [the specification](spec.md).

- A project contains application context and versioned assessments. An assessment contains decision units; each decision compares 2–5 scoped candidates.
- Every confirmed requirement is mapped explicitly to relevant decisions. Every applicable requirement/candidate pair receives a verdict, including unknown. Unmapped requirements block finalization.
- Evidence is a separate versioned entity. A finding can reference multiple evidence records, preserving both sides of a conflict. Unknown findings record the research attempted even when no supporting excerpt exists.
- Preserve source URL/type, excerpt and locator, retrieval time, known publication/update time, content hash, collection method, and retention permissions. Do not invent missing dates.
- Confidence is derived from source suitability/tier, verification, and freshness using a versioned policy. It is not model self-confidence or a probability of truth. Policy cutoffs still need approval.
- Missing documentation does not prove a capability is absent. `unmet` requires evidence of failure against the scoped requirement.
- Separate hard constraints from preferences. Unknown and conflicting hard constraints prevent an unconditional recommendation. Weights never cancel a failed hard constraint; missing evidence never receives an invented neutral score.
- Verification includes deterministic link/reference/excerpt/coverage checks and semantic claim support checks. An accessible URL is not proof of entailment. A model verifier is fallible and evaluated against human labels.
- Reports separate vendor-documented facts, independent observations, assumptions, and measured results. No production capability is inferred from a public website alone.
- Human acceptance binds to a specific report and evidence revision. Changes invalidate acceptance; preserve history and never mutate accepted records silently.

## 9. Evaluation strategy before agent expansion

Proposed starter corpus: 20–30 permitted source artifacts and at least 40 labeled requirement/candidate cases in the selected category. These sizes are planning proposals; dataset rights, human labeling effort, and the pilot determine the final scope. Separate development fixtures from a held-out release set. Include unknowns, contradictory sources, stale pricing, missing publication dates, blocked sources, edition differences, prompt injection, and migration assumptions.

Keep source hashes, source permissions, provenance, expected verdict, relevant excerpts, rationale, and label reviewer. Use synthetic adversarial fixtures where copying rights are unclear; synthetic examples test controls, not real vendor accuracy. Resolve label disagreements explicitly and avoid training prompts on held-out answers.

| Metric/control | Proposed release rule |
|---|---|
| Required fields, evidence referential integrity | 100% on release cases |
| Applicable requirement/candidate coverage | 100%; unknown counts as covered but not resolved |
| Unsupported critical factual claims | Zero observed in held-out release review; report sample size |
| Evidence availability and excerpt matching | Every asserted finding has retrievable retained support or an explicitly flagged re-verification block |
| Extraction and verdict accuracy | Report per-field/per-verdict results; numerical thresholds set after hand-labeled baseline, before framework comparison |
| Faithfulness | Human-labeled support precision/recall; calibrate any model judge against these labels |
| Repeatability | At least 3 repeats per selected case; measure verdict agreement, evidence overlap, recommendation and routing stability |
| Budget/security/review gates | No overspend in bounded test scenarios; denied actions stay denied; acceptance cannot be bypassed |
| Latency and cost | Median, p95 where sample size permits, total cost and per-stage breakdown under agreed limits |

Evaluate frozen-corpus runs separately from live discovery. Offline citation resolution means resolving the recorded artifact and locator; live URL accessibility is a separate check. Repeatability measurements do not imply identical LLM answers. Every prompt change requires an eval run before merging. LLM judges supplement semantic review; they do not replace deterministic field, coverage, arithmetic, or reference checks.

## 10. Milestones and dependency order

See [milestones](milestones.md) for objective, deliverables, dependencies, tests/evals, and done conditions for every milestone.

Build order: product/evidence design → framework spike → approved foundation → one-vendor research → verification → complete reviewed comparison → internal MCP → routing expansion → linked category and existing-stack validation → release hardening. External MCP and minimum deterministic routing/budget controls are exercised early; their dedicated milestones expand them rather than introduce them late.

URL profiling, private integrations, active benchmarks, and optional specialist agents follow the first complete release. No calendar delivery promise is made until time availability, hosting, budget, and pilot scope are known.

## 11a. Current backend layout (after the restructure)

```text
backend/src/vendor_intelligence/
  limits.py            termination and safety guards only
  api/                 main.py (app), chat.py (routes), auth.py (Supabase JWT)
  agents/              lead, worker (researcher node), researcher (tool loop),
                       verifier, cost, writer, chat (intake agent), prompts
  graph/               workflow (build_research_graph), state, gaps, routing, handlers
  tools/               hosts, identity (verify the official domain), fetch (public HTTPS),
                       search (Exa MCP)
  providers/           base (ChatProvider), config (configured_provider), groq, bedrock,
                       admission (free-tier quota), errors
  domain/              contracts, pricing, intake, chat_contracts
  storage/             database, chat_models, chat_store, legacy_models
  observability/       tracing
```

Rule of thumb: an agent module holds a prompt-driven job, `graph/` holds wiring and what
happens around a node (routing, error handlers), `tools/` holds anything that touches the
network or untrusted content, and `domain/` holds plain code that never calls a model.

## 11. Proposed repository layout

The following is a proposal only. Creating these application directories requires approval.

```text
Agents.md
README.md
docs/
  plan-of-action.md
  context/project-brief.md
  spec.md
  milestones.md
  decisions/0001-framework-spike-plan.md
apps/
  web/                         # Next.js/TypeScript interface
backend/
  pyproject.toml
  src/vendor_intelligence/
    api/                       # HTTP routes, auth, event/progress endpoints
    domain/                    # Requirements, evidence, findings, review rules
    persistence/               # Database mappings, repositories
    workflows/                 # Confirmed LangGraph orchestration
    research/                  # Acquisition, source parsing, category criteria
    verification/              # Deterministic and semantic checks
    routing/                   # Versioned deterministic provider selection
    harness/                   # Budgets, allowlists, execution policy
    mcp/                       # Client and internal server entry point
    observability/             # Redaction and trace propagation
    worker/                    # Dispatch, leases, cancellation, recovery
  migrations/
  tests/
evals/
  manifests/                   # Versioned cases, hashes, permissions
  fixtures/                    # Only redistributable/synthetic material
  labels/
  runners/
  results/                     # Small reviewed summaries; raw artifacts ignored
config/
  categories/
  routing/
  evidence-policy/
spikes/langgraph/               # Chosen-stack integration validation
infra/                         # Compose and later selected deployment config
.github/workflows/             # Quality and eval gates
```

Keep separate concerns as modules, not separately deployed services. Add a module when its first slice needs it. Private snapshots, run artifacts, secrets, and provider responses do not belong in the public repository.

## 12. Reference repository register

Carry forward the earlier investigation as provisional reference research, not fresh activity verification. No external skill is installed or executed, and no code is copied.

| Reference | Evidence from prior check | Planned use and disposition |
|---|---|---|
| [salespeak-ai/buyer-eval-skill](https://github.com/salespeak-ai/buyer-eval-skill) | Public; MIT license checked. Cached commit listing showed work through 2026-04-30; latest activity unconfirmed. [License](https://github.com/salespeak-ai/buyer-eval-skill/blob/main/LICENSE), [history](https://github.com/salespeak-ai/buyer-eval-skill/commits/main/) | Provisional primary product reference: claims/evidence, gaps, decision briefs. Review external requests and scoring differences before reuse. |
| [AmitaKashid/evidenceops](https://github.com/AmitaKashid/evidenceops) | Public; GitHub/README identify MIT. Latest activity unverified. README describes synthetic corpus and deterministic default provider. | Provisional architecture reference for cost arithmetic, verification, evals, and review. Demo results do not prove real-model quality. |
| [TobiOnibudo/vendor_lens](https://github.com/TobiOnibudo/vendor_lens) | Public; no license visible in inspected root; activity unverified. | Drop from main shortlist: spend/contracts focus and reuse permission unconfirmed. |
| [warsang/vendorlens](https://github.com/warsang/vendorlens) | Primary-source retrieval failed. | Hold outside verified shortlist; do not infer absence. License/activity/existence need primary-source confirmation. |
| [usnistgov/agentic-research-evaluation-probes](https://github.com/usnistgov/agentic-research-evaluation-probes) | GitHub showed archived 2026-10-05. | Exclude from maintained dependency shortlist; conceptual citation-evaluation reading only. |
| [langchain-ai/open_deep_research](https://github.com/langchain-ai/open_deep_research) | GitHub showed MIT and archived 2026-08-21. | Exclude from maintained implementation shortlist. |

Other names in the user's broader reference list remain unverified: Multi-Agent-Research-Assistant, AgentDesk, AI Assurance Toolkit, Open Market Research MCP, paperclipai/paperclip, deepseek-ai/deepseek-harness, n8n-io/nod, cloudflare/security-audit-skill, and langchain-ai/langchain. Names without owner/repository are ambiguous. Do not invent identities, fix names silently, or use these before existence, exact license, and dated activity checks. A protocol/package dependency also needs its own release and license check even if its official docs were consulted.

Before retaining a reference for implementation, record exact repository, license text, last non-bot substantive activity, archive status, commit SHA, useful paths, and limits. The current shortlist is provisional because fresh activity verification was incomplete. Failed retrieval is a verification limitation, not evidence that a repository is unsuitable.

## 13. Open decisions and next action

Discuss one question at a time, updating this plan without treating a recommendation as approval:

1. First user scenario: new application, named comparison, or existing stack review.
2. Pilot category and first two scoped candidates.
3. Free quotas/credits only initially; confirm eligible accounts, bounded calls/tokens and per-assessment allowance, evaluation allocation, and any future paid-spend approval separately.
4. Available model providers, data-sharing restrictions, and initial model classes.
5. Agree the validation fixtures and call allowance for the confirmed LangGraph integration.
6. Web UI choice and pilot deployment region/service, identity provider, and operational budget.
7. Confirm initial external MCP, search service, and credential permissions.
8. Dataset source rights, labeling responsibility, held-out cases, freshness windows, quality and latency thresholds.

After reviewing the plan, approve or revise scope and stack direction before scaffolding. Paid experiments also require an agreed spending limit. Split each approved milestone into small tasks, with executable checks and acceptance criteria, immediately before implementation. Do not invent runnable project commands before configuration exists.

## 14. Immediate planning checklist

- [x] Record the broader product direction and three entry points.
- [x] Propose end-to-end architecture, stack alternatives, repository layout, and release sequence.
- [x] Preserve open decisions and reference verification limitations.
- [ ] Confirm the first user scenario and pilot.
- [ ] Confirm budgets, providers, deployment, and dataset responsibilities.
- [x] Authorize the initial build and subsequent persistence slice.
- [x] Initialize version control and publish the reviewed foundation through PR #1 in the personal repository.
- [x] Confirm LangGraph, Langfuse, PostgreSQL, FastAPI, and Next.js; exclude Agno and a LangChain application layer from the initial stack.
- [ ] Run the approved framework validation spike and publish measured evidence.

## Change history

- 2026-12-04: Updated framework direction following the user's explicit choice of LangGraph primary. Replaced the equal-time selection contest with LangGraph validation and a smaller Agno complexity comparison; retained implementation approval and all reliability gates.


- 2026-12-04: Confirmed LangGraph, Langfuse, PostgreSQL, FastAPI, and Next.js. Removed the Agno comparison and direct LangChain layer from the active plan; retained chosen-stack integration checks.

- 2026-12-04: Added confirmed free-credit and CI/CD direction, personal non-commercial demo scope, proposed service choices, and documented hosted-worker limits.
