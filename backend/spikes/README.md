# Spikes

Throwaway experiments. They need dependencies that are not part of the project, so they run
with temporary ones and are excluded from lint and CI.

## create_agent versus the custom researcher loop (2026-12-08)

Question: would rebuilding the researcher on LangChain's `create_agent` and its middleware
beat our hand-written loop on quality, cost and latency?

Setup: identical inputs and identical tool definitions (names, descriptions, JSON schemas, one
shared `run_tool`), Claude Sonnet 5.5 on Bedrock, two cases (Langfuse with pricing, Render
hosting), results judged by the same independent verifier. Effective input counts cached
tokens at a tenth of the price.

```powershell
cd backend
$env:MODEL_PROVIDER = "bedrock"
uv run --with langchain --with "langchain-aws[anthropic]" --env-file ../.env python spikes/compare.py --repeat=3
```

| Case | Variant | Time | Calls | Effective input | Verified findings |
|---|---|---|---|---|---|
| Langfuse | custom loop, no caching | 24 s | 5 | 28,097 | equal |
| Langfuse | `create_agent`, caching and clearing | 28 s | 5.5 | 25,321 | equal |
| Langfuse | custom loop, system prompt cached | 33 s | 5.3 | 23,543 | equal |
| Render | custom loop, no caching | 28 s | 5 | 28,634 | 3 of 3 |
| Render | `create_agent`, caching and clearing | 29 s | 7 | 24,776 | 3 of 3 |
| Render | custom loop, system prompt cached | 28 s | 5 | 16,306 | 3 of 3 |

Result: quality and time were the same. `create_agent` made more model calls on one case and
only matched the custom loop once the loop also got prompt caching, which needs no framework.
Decision: keep the custom loop, adopt native prompt caching (done in
`providers/bedrock.py`). Feasibility notes: `ChatAnthropicBedrock` accepts
`thinking={"type": "between_tools"}` and `output_config={"effort": "medium"}`; installing
`langchain` and `langchain-aws[anthropic]` adds about 50 packages and no `langchain-classic`.
Re-evaluate if we move to LangChain chat models for tracing or middleware.

## LangGraph error handlers and idle timeouts (2026-12-08)

`langgraph_handler_semantics.py` checks, on the installed langgraph 1.2.25, how a node
`error_handler` and `idle_timeout` behave in our graph shape (a `Send` fan-out with a reducer
key). Findings: a handler can take the runtime context; a hung worker is cut off by its idle
timeout while the others finish; and a handler's update does not follow the node's normal
edges, so a handler must name its next node with `goto`. Run it with
`uv run python spikes/langgraph_handler_semantics.py` from `backend/`.


## checkpoint_resume.py (2026-12-09)

Offline check that the research graph runs under a LangGraph checkpointer and resumes after a
crash (no model calls; `uv run python spikes/checkpoint_resume.py` from `backend/`). Result: the
state serialises, a run killed inside `synthesize` is checkpointed with `next = ('synthesize',)`,
and resuming on the same thread with a fresh context re-runs only `synthesize` and its check; the
plan, 10 researcher steps, 2 verifications and the review are not repeated. Notes: the registered
types need `allowed_msgpack_modules` (the library warns that unregistered types will be blocked in
a future version); checkpoints hold the researcher workspaces and fetched pages, so size and the
"full pages are ephemeral" promise need a retention decision; the in-memory caches on the context
(`workspaces`, `verified`) are not checkpointed, so a resume mid-gap-loop re-verifies and
researches follow-ups from scratch.
