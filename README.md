# TechDiligence

Evidence-driven technology evaluation for engineering and AI teams. Compare platforms, infrastructure, APIs, and developer tools using verified technical evidence.

The AI Technical Vendor Intelligence product will compare scoped candidates against user-confirmed requirements, verify claims, preserve unknowns/conflicts, and require human review.

## Current working slice

Chat interprets requirements and presents a reviewable brief: what you need and want become requirements, facts about your situation (team, traffic, stack) become background. Confirmation starts a LangGraph lead that plans the candidates, parallel tool-using researcher agents (one per candidate), an independent evidence verifier, a pricing step and a recommendation check. The report shows a complete requirement/candidate matrix, exact source excerpts, verification reasons, unknown/conflicting findings and, when you state a monthly budget and your volume, a cost table whose arithmetic is computed by code from verified published prices. Human acceptance binds to the reviewed report and brief; corrections require a new reviewed version. There is no keyword-based approval lookup or mandatory project/save form.

Sign-in is optional. Guests keep chat, review state and results only in browser/request memory, with no PostgreSQL or Langfuse export. Guest state expires after an hour or backend restart. Signed-in history, evidence reports, pre-call routing records, usage, latency and acceptance state persist automatically with ownership checks. Apply migration 0004 before using signed-in research. Legacy project/draft tables remain preserved, while their routes return 404.

Public discovery consumes the official Exa MCP search service through the official Python MCP SDK. It works without a key, but the keyless tier is rate limited and repeated runs can hit it (the report then says the search service was rate limited); set `EXA_API_KEY` (a free Exa account) for your own allowance; no paid fallback or arbitrary MCP tools are enabled. Search results are untrusted discovery hints. Controlled HTTPS fetch checks robots, pins public DNS addresses, rejects credentials/query strings/private networks, follows redirects only inside the already-verified vendor domain (at most three hops, every hop re-checked), and bounds time and bytes. Full pages remain ephemeral; the model selects passage IDs and code retains exact excerpts. Initial factual verdicts require a vendor domain verified at run time (its label matches the vendor name and a same-named GitHub organization lists it as its website) plus verifier support. Unrecognized, blocked, stale or unsupported evidence remains unknown.

Models are configuration: `MODEL_PROVIDER=groq` (free tier, slow) or `MODEL_PROVIDER=bedrock` (Claude Sonnet 5.5 on Amazon Bedrock through the standard AWS credential chain, `AWS_REGION`, `BEDROCK_MODEL_ID`), plus `GROQ_CHAT_MODEL`. Understanding and planning use strict structured outputs. Each candidate is researched by a tool-using LangGraph agent (search, fetch, find/read passages, record findings, finish) whose context is rebuilt from a compact ledger each step, so requests stay small. SSE sends real stages, including each tool the agent calls. There are no artificial caps on message length, turns, tokens, pages or model calls; only termination guards (a per-agent step guard, repeat/error detection and a one-hour hang guard, `RESEARCH_TIMEOUT_SECONDS`) and the provider's own limits. The free Groq tier allows 8,000 tokens per minute, so runs wait for reported capacity and can be slow; a quota error stops the run without retrying. `GROQ_MIN_CALL_INTERVAL_SECONDS` optionally adds a fixed gap (default 0).

Keep this development build on loopback. It is request-scoped, without durable workers/restart recovery or shared multi-process abuse controls. Langfuse exports signed-in metadata/model usage/tool spans when configured; credentials and synthetic OTLP ingestion were accepted, but trace readback/dashboard visibility remains unconfirmed. Synthetic evals and a small live retrieval smoke do not establish broad vendor accuracy or production readiness.

## Local development

Requires Python 3.12+, uv 0.8.14, Node.js 22+, and npm 10.9.3. Dependency lockfiles are tracked. Chat needs model credentials in the ignored root `.env`: either a personal Groq key (`MODEL_PROVIDER=groq`, free tier, slow) or AWS credentials with access to Claude on Amazon Bedrock (`MODEL_PROVIDER=bedrock`, `AWS_REGION`, `AWS_ACCESS_KEY_ID`, `AWS_SECRET_ACCESS_KEY`; Bedrock is billed to your AWS account). Automated tests use a synthetic provider and need no model credentials. Real GitHub login needs configured Supabase settings. The app cannot control provider billing configuration.

From `backend/`:

```powershell
uv sync --locked
uv run --env-file ../.env alembic upgrade head
uv run --env-file ../.env uvicorn vendor_intelligence.api.main:app --host 127.0.0.1 --port 8000
# On Windows also add: --loop vendor_intelligence.api.loop:new_loop  (graph checkpoints need it)
```

In a second terminal, from `apps/web/`:

```powershell
npm ci --ignore-scripts
npm run dev
```

Open [the local UI](http://127.0.0.1:3000). API schema: [local OpenAPI UI](http://127.0.0.1:8000/docs). The frontend forwards chat through a same-origin streaming bridge. `INTERNAL_API_ORIGIN` is server-controlled; never take it from user input. Dependency install scripts are disabled by `.npmrc`.

Missing database/auth settings disable protected routes with 503; guest chat needs only the model configuration. Use `http://127.0.0.1:3000` consistently with the configured Supabase redirects. Set Next.js server-only auth variables in `apps/web/.env.local`; keep model credentials in root `.env`, never a frontend/public variable. See [manual setup](docs/manual-setup.md).

If uv's default cache is unavailable in a restricted environment, point `UV_CACHE_DIR` to an ignored workspace directory. The build session installed a workspace-local Python under `.tools/python`; that toolchain is not part of the source repository.

## Try it

With the API and web app running, open http://127.0.0.1:3000, paste a message exactly as written, read the brief the assistant shows, then reply `confirm` (or send a correction first). On Claude via Bedrock a research run takes one to two minutes and costs roughly $0.30 to $0.50; on the free Groq tier expect it to be much slower. Each report lists its limits and every source it used.

**1. Observability with a budget** (three platforms, cost at your volume)

> ok so i'm building a ticket booking agent. basically a few llm agents that search events, check if seats are available and then actually book through a payment api. i need to see whats going on inside it when something breaks, like which agent called which tool and why a booking failed. we're a team of 5, doing around 5k bookings a day, probably 10ish traces per booking. i dont want to spend more than 150 a month on this. would be nice to self host because theres customer data in there but not a dealbreaker. no idea about data residency yet

Look for: tracing needs as requirements, team and traffic listed as background, and a cost table with the arithmetic (for example a plan priced from its published rate against your 1.5 million traces a month). The budget row stays `unknown` when self-hosting or plans priced by quote cannot be priced, rather than guessing.

**2. Where to host a backend** (platforms compared on long requests)

> where should i host the backend for my ai agent app? its a fastapi service, it calls claude and a couple of other apis, some requests run for like 2-3 minutes so serverless timeouts scare me. i also need a postgres db. just me and one other dev right now, so i dont want kubernetes or anything heavy. would like to deploy straight from github. under 50 bucks a month for now

Look for: the 2-3 minute requirement judged against each platform's own documented request limits, evidence excerpts you can open, and `unknown` wherever a platform's docs do not settle the question. The recommendation is provisional and you accept or correct it in chat.

More cases are in [backend/evals/manual_test_cases.md](backend/evals/manual_test_cases.md).

## Checks

From `backend/`:

```powershell
uv run pytest -m "not postgres" -q
uv run ruff check .
uv run mypy src
uv run pip-audit --local
```

The full suite (`uv run pytest -q`) also requires `TEST_DATABASE_URL` pointing to a disposable PostgreSQL database with schema-create permission. Tests migrate a unique schema and remove only that schema. They fail rather than silently skip when that database is missing. CI creates and removes the test database automatically, including synthetic browser-role grants to exercise the access lockdown.

From `apps/web/`:

```powershell
npm run lint
npm run typecheck
npm run build
npm audit --audit-level=high
```

To run the database and browser tests locally (Docker Desktop running), start a throwaway Postgres
on its own port, never your development database, and give it the browser roles CI simulates:

```bash
PW=$(python -c "import secrets; print(secrets.token_urlsafe(24))")
docker run --detach --name techdiligence-test-local --env POSTGRES_PASSWORD=$PW \
  --env POSTGRES_DB=techdiligence_test --publish 127.0.0.1:55432:5432 postgres:17-alpine
# once it accepts connections, in each database you will use (techdiligence_test and a second
# one for browser tests, created with CREATE DATABASE techdiligence_browser_test):
#   CREATE ROLE anon NOLOGIN; CREATE ROLE authenticated NOLOGIN;
#   ALTER DEFAULT PRIVILEGES GRANT ALL ON TABLES TO anon, authenticated;
export TEST_DATABASE_URL=postgresql+psycopg://postgres:$PW@127.0.0.1:55432/techdiligence_test
```

For the browser suite use the second database in `TEST_DATABASE_URL` and run `npx playwright install
chromium` once (it must match the installed Playwright version).

For browser tests, set `TEST_DATABASE_URL` to a disposable PostgreSQL database with schema-create permission, then run from `apps/web/`:

```powershell
npx playwright install chromium
npm run test:e2e
```

Playwright starts its own frontend on port 3000 and a test-only FastAPI/Auth fixture on port 8001; keep those ports free. `BROWSER_TEST_ORIGIN=http://127.0.0.1:3001` selects another frontend port. It requires `uv sync --project backend --locked` first. Tests exercise streamed LangGraph execution, guest privacy, cancellation, automatic signed-in history, PKCE, JWT verification, PostgreSQL migrations/ownership, and responsive layouts. The synthetic model override exists only in the test server. The fixture removes its unique schema on graceful shutdown; discard the test database after an interrupted run.

Intake accepts uncertainty, preserves preferences, and records user-input provenance. Deterministic validation checks that cited user excerpts exist; semantic correctness still requires evals and human review.

From the repo root, `uv run --project backend --env-file .env python backend/evals/run_understanding.py --live` explicitly permits four bounded synthetic model calls. Cases cover natural summaries, approval, corrections, and explanations, without fixed topic headings or phrase matching. Review output against the included rubrics. The obsolete question-only eval runner and corpus have been removed. Research evals use a self-authored CC0 synthetic corpus. Run `uv run --project backend --env-file .env python backend/evals/run_research.py --live` for the bounded comparison eval, or add `--recommendation-only` for two final-recommendation checks. They record prompt/corpus hashes and usage. Quota failure means an incomplete/failed eval, never a pass.

## Containers

```powershell
docker compose up --build
```

First set a unique URL-safe `POSTGRES_PASSWORD` in an ignored root `.env` (copy `.env.example` only if `.env` does not already exist). The stack runs PostgreSQL, a one-shot Alembic migration, FastAPI, and Next.js; the API waits for a healthy database and successful migration. Web/API ports bind to loopback; the database defaults to loopback port 5433, overridable with `POSTGRES_PORT`. Data survives container recreation in a named volume. An independent research worker is still a later slice.

Compose uses its own internal database URL. Native backend development needs `DATABASE_URL` separately. Do not point destructive test/migration experiments at a hosted or valuable database. Application tables have RLS enabled with no browser policies and public/browser grants revoked: access goes through the authorized backend using server-only table-owner credentials. A restricted production database role remains part of hosted-release hardening.

## CI/CD

The initial GitHub Actions workflow checks backend tests/lint/types, frontend lint/types/build, lockfile audit, and the real local browser path. It has read-only repository permissions, pinned Actions, and no deployment/provider secrets. The source repository is [Saiprathap123/TechDiligence](https://github.com/Saiprathap123/TechDiligence); checks run on pull requests and pushes to main. Repository branch protection must be configured separately. Delivery automation follows once a hosting target, credentials, and smoke/rollback checks exist; no application is automatically deployed now.

## Architecture and plans

- [Plan of action](docs/plan-of-action.md)
- [Product specification](docs/spec.md)
- [Milestones](docs/milestones.md)
- [Free-tier and CI/CD research](docs/free-tier-and-ci-cd-plan.md)
- [Cloudflare assessment](docs/cloudflare-assessment.md)
- [Build progress and verification](docs/build-progress.md)
- [Manual Supabase/GitHub setup](docs/manual-setup.md)
- [Historical owner-scoped persistence slice](docs/persistence-slice.md)
- [Historical browser sign-in and drafts](docs/browser-drafts-slice.md)

LangGraph orchestrates bounded reasoning steps. A lead coordinates parallel per-vendor workers sharing one researcher definition, followed by independent verification. Extra specialist roles still require measured benefit. Deterministic model routing and official-SDK MCP connections remain required capabilities, independent of agent count. No employer code, prompts, documents, data, or proprietary details belong in this public project.
