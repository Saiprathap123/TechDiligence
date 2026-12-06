# TechDiligence

Evidence-driven technology evaluation for engineering and AI teams. Compare platforms, infrastructure, APIs, and developer tools using verified technical evidence.

The AI Technical Vendor Intelligence product will compare scoped candidates against user-confirmed requirements, verify claims, preserve unknowns/conflicts, and require human review.

## Current working slice

A conversational agent interprets each message in context, explains questions, and synthesizes a reviewable understanding of the user's technical decision. Summary headings are chosen by the model. There is no approval-word lookup or fixed question count. Corrections revise the brief; approval confirms the reviewed version instead of becoming another requirement. Research, evidence verification, and recommendations remain unconnected, and requests to proceed clearly show that execution is blocked.

Sign-in is optional. Guests keep conversation and signed, history-bound review state only in browser/request memory, with no PostgreSQL history or Langfuse export. Guest state expires after one hour or a backend process restart. Signed-in conversations automatically persist requirements, review state, routing, run lifecycle, usage, latency, and activity with owner isolation. Migration 0003 adds nullable state columns. The project/draft APIs, scope-preview endpoint and browser workspace bridge are retired (404). Existing tables and migration history remain intact; legacy mappings exist only for schema preservation. The current UI uses the chat API.

The deterministic route uses Groq `openai/gpt-oss-120b`, strict structured output, medium reasoning, at most 2,048 output tokens per call, a 45-second deadline, bounded context, twenty turns, two concurrent executions per process, and no retries or fallback. SSE shows real processing stages and delivers text after validation. Structured responses are not raw token streams. Langfuse can export signed-in metadata when privately configured; hosted export remains unverified. Keep this development build on loopback. MCP, research, durable workers, multi-process guest-state support, and global abuse controls are subsequent features.

## Local development

Requires Python 3.12+, uv 0.8.14, Node.js 22+, and npm 10.9.3. Dependency lockfiles are tracked. Chat needs a personal Groq key in the ignored root `.env`; automated tests use a synthetic provider and need no model credentials. Real GitHub login needs configured Supabase settings. Free quota depends on your Groq account; the app cannot control provider billing configuration.

From `backend/`:

```powershell
uv sync --locked
uv run --env-file ../.env alembic upgrade head
uv run --env-file ../.env uvicorn vendor_intelligence.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, from `apps/web/`:

```powershell
npm ci --ignore-scripts
npm run dev
```

Open [the local UI](http://127.0.0.1:3000). API schema: [local OpenAPI UI](http://127.0.0.1:8000/docs). The frontend forwards chat through a same-origin streaming bridge. `INTERNAL_API_ORIGIN` is server-controlled; never take it from user input. Dependency install scripts are disabled by `.npmrc`.

Missing database/auth settings disable protected routes with 503; guest chat needs only Groq configuration. Use `http://127.0.0.1:3000` consistently with the configured Supabase redirects. Set Next.js server-only auth variables in `apps/web/.env.local`; keep the Groq key in root `.env`, never a frontend/public variable. See [manual setup](docs/manual-setup.md).

If uv's default cache is unavailable in a restricted environment, point `UV_CACHE_DIR` to an ignored workspace directory. The build session installed a workspace-local Python under `.tools/python`; that toolchain is not part of the source repository.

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

For browser tests, set `TEST_DATABASE_URL` to a disposable PostgreSQL database with schema-create permission, then run from `apps/web/`:

```powershell
npx playwright install chromium
npm run test:e2e
```

Playwright starts its own frontend on port 3000 and a test-only FastAPI/Auth fixture on port 8001; keep those ports free. `BROWSER_TEST_ORIGIN=http://127.0.0.1:3001` selects another frontend port. It requires `uv sync --project backend --locked` first. Tests exercise streamed LangGraph execution, guest privacy, cancellation, automatic signed-in history, PKCE, JWT verification, PostgreSQL migrations/ownership, and responsive layouts. The synthetic model override exists only in the test server. The fixture removes its unique schema on graceful shutdown; discard the test database after an interrupted run.

Intake accepts uncertainty, preserves preferences, and records user-input provenance. Deterministic validation checks that cited user excerpts exist; semantic correctness still requires evals and human review.

From the repo root, `uv run --project backend --env-file .env python backend/evals/run_understanding.py --live` explicitly permits four bounded synthetic model calls. Cases cover natural summaries, approval, corrections, and explanations, without fixed topic headings or phrase matching. Review output against the included rubrics. The obsolete question-only eval runner and corpus have been removed. Research evals require a separate permission-checked evidence corpus.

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

LangGraph orchestrates bounded reasoning steps. We start with one researcher rather than describing every graph node as an agent. Deterministic model routing and official-SDK MCP connections remain required capabilities, independent of agent count. No employer code, prompts, documents, data, or proprietary details belong in this public project.
