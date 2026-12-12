# TechDiligence

An agent harness around Claude for technology decisions. The model proposes: which options to
look at, what to search, what a page says. The harness decides what is allowed to count. A claim
stands only if it cites text the agent was actually shown and an independent verifier supports it,
prices are computed by code, a run that stops resumes where it left off, and anything the evidence
does not settle stays `unknown`.

On top of that harness sits a product: describe what you are building and the options you are
weighing, and TechDiligence researches each option's own documentation and returns a reviewable
report with cited excerpts, a cost table for your usage, and a conditional recommendation or an
explicit abstention.

Built with LangGraph, FastAPI, Next.js, PostgreSQL and Claude on Amazon Bedrock.

## The model proposes, the harness decides

| Concern | The model | The harness guarantees | Where |
|---|---|---|---|
| Grounding | Reads pages, picks passages, writes findings | A finding cites only passages the agent was shown, and code copies the exact excerpt. Excerpt validity is 1.00 on the offline eval corpus | `agents/researcher.py` |
| Truth | Proposes a verdict | An independent verifier must support it, otherwise it is `unknown`. No false `met` on the eval corpus | `agents/verifier.py`, `domain/contracts.py` |
| Sources | Chooses what to search and fetch | Searches stay on the vendor's verified domains. Identity needs a matching name and a GitHub organization that lists the site | `tools/identity.py`, `tools/search.py` |
| Numbers | Copies published prices | Code does all arithmetic and shows its steps. A plan the volume outgrows never fits a budget | `agents/cost.py`, `domain/pricing.py` |
| Control flow | Decides what to research next | Code routes the graph and bounds it: step guards, no-progress rules, round limits and timeouts | `graph/`, `limits.py` |
| Recovery | Nothing | Checkpointed in PostgreSQL. A run killed mid-way resumes there and repeats no finished research (tested) | `storage/checkpoints.py` |
| Humans | May ask a question | Code decides who may be asked, how often and when. Answers are scope, never evidence. Every question can be skipped | `agents/ask.py` |
| Tools | Calls what it is offered | Allowlisted tools only, a token per server, read-only GitHub. Everything a tool returns is untrusted data | `tools/mcp_registry.py`, `tools/fetch.py` |
| Visibility | Nothing | Every call is traced with latency, tokens and cost. Frozen cases score verdicts, citations and consistency | `observability/`, `evaluation/` |

## What a run looks like

1. **Brief.** You write what you need in plain language. The assistant restates it as a reviewable
   brief: requirements, preferences, background facts and the options you named. You confirm or correct.
2. **Plan.** A lead agent researches the options you named (and chooses its own only when you named
   fewer than two). If it picks vendors you did not name, it asks you first (signed in).
3. **Research.** One researcher agent per candidate, in parallel, chooses its own tools: search,
   fetch, find and read passages, read-only GitHub, record findings and published price plans.
4. **Verification.** An independent verifier checks each finding against the exact excerpts it cites.
   Unresolved requirements go back for targeted follow-up research until progress stops.
5. **Cost.** Plain code, never the model, computes monthly cost for your stated usage from verified
   price plans, and checks it against your budget if you gave one.
6. **Report.** A requirement-by-candidate matrix, every excerpt with its source, a cost table, tradeoffs,
   risks, what would change the decision and the sources. Claude's native citations link each `[n]`
   to the excerpt it rests on. Export to PDF, Word or Excel. You accept the report or send corrections.

When an agent reaches a decision only you can make (which edition you mean, your expected usage,
whether another round of research is worth the spend), the run pauses with a question, and your
answer continues the same run. Every question can be skipped.

## Engineering notes

- **Evidence is enforced in code.** A finding can cite only passages the agent actually retrieved;
  `met` and `unmet` need an exact excerpt from a source attributed to the vendor plus verifier
  support; missing evidence is `unknown`; conflicting sources keep both excerpts. Confidence is
  derived from source tier and verification, never from the model.
- **Vendor identity is verified at run time.** An official domain is trusted only when its name
  matches the vendor and a same-named GitHub organization lists it as its website. A product and its
  parent company are each verified, so a product's own site counts.
- **Durable runs.** The graph is checkpointed in PostgreSQL per conversation. An interrupted run
  resumes from its last saved step without repeating finished research, and questions use
  LangGraph's `interrupt()` and `Command(resume=...)`.
- **Tools through MCP.** Exa search and a read-only GitHub connector use the official MCP SDK. Each
  server has an allowlist of tools and its own token; a GitHub repository counts as official only
  when it belongs to the organization verified for that vendor. Everything a tool returns is
  treated as untrusted data.
- **Safe fetching.** HTTPS only, DNS-pinned public addresses, robots.txt checks, no credentials or
  private networks, redirects only inside the verified vendor domain, bounded time and size.
- **Observability and evals.** Every turn is traced in Langfuse with latency, tokens and cost per
  model call. An offline eval harness scores frozen, hand-labelled cases for verdict accuracy, false
  `met` verdicts, citation validity and run-to-run consistency, and `backend/evals/run_live.py` runs
  a brief end to end against the live web.
- **Security.** Supabase sign-in with PostgreSQL row-level security (guests are never stored),
  owner-scoped data, secret masking in traces, and CI that runs the backend suite against real
  PostgreSQL and a Playwright browser suite.

## Results

| Run | Candidates | Requirements | Cited excerpts | Cells verified `met` | Time | Cost |
|---|---|---|---|---|---|---|
| Auth for a small SaaS | Clerk, Auth0, Supabase Auth | 5 | 52 | 14 of 15 | about 2 min | $0.58 |

Claude Sonnet 5.5 on Amazon Bedrock, from the vendors' own documentation, at list price. A cell
without verified evidence is reported as `unknown`, not guessed. The offline eval corpus
(four hand-labelled cases, including a page with an injected instruction and a vendor with no
documentation) scores 1.00 on verdict accuracy, excerpt validity and consistency, with no false
`met`. These are small, self-authored cases and show the checks work, not broad vendor accuracy.

### A harder case

[`backend/evals/live_cases/b2b_auth.txt`](backend/evals/live_cases/b2b_auth.txt) is a long, realistic
brief: a 12-person B2B startup replacing its login system, comparing Clerk, Auth0, Supabase Auth,
WorkOS and Keycloak. It has 13 requirements once joined ones are split (Google and Microsoft login,
SAML SSO, SCIM provisioning, organizations, MFA, audit logs, EU data residency, passkeys, user
export with password hashes, self-hosting, a six-week deadline), 50,000 monthly users, 20 SSO
connections and a $1,500 monthly cap. Run it end to end against the live web:

```powershell
cd backend
uv run --env-file ../.env python evals/run_live.py evals/live_cases/b2b_auth.txt
```

It takes a few minutes and costs a few dollars on Bedrock. Things the report did on this brief:
it kept all five vendors you named, found a vendor's own statement that it offers no regional data
residency (Clerk, `unmet`), computed WorkOS single sign-on for 20 connections at $2,500 a month
against the $1,500 cap, and abstained from a recommendation because no candidate had verified
support for every hard requirement.

## Using it

Models are configuration: `MODEL_PROVIDER=bedrock` (Claude Sonnet 5.5 through the standard AWS
credential chain, `AWS_REGION`, `BEDROCK_MODEL_ID`) or `MODEL_PROVIDER=groq` (free tier, slower).
Sign-in is optional: guests keep nothing, signed-in users get saved history, resumable runs and
questions. Search uses the official Exa MCP service; set `EXA_API_KEY` (a free Exa account) for your
own rate allowance. Set `GITHUB_MCP_TOKEN` to let researchers read vendors' repositories, read-only.
`HUMAN_QUESTIONS=off` turns the mid-run questions off. Run it on loopback for now: it is a local
build and no hosted deployment is provided yet.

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

With the API and web app running, open http://127.0.0.1:3000, paste a message exactly as written, read the brief the assistant shows, then reply `confirm` (or send a correction first). On Claude via Bedrock a run takes a few minutes and costs roughly $0.50 for three candidates and a few dollars for five with many requirements; the free Groq tier is much slower. Each report lists its limits and every source it used.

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
