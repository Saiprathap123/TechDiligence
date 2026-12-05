# TechDiligence

Evidence-driven technology evaluation for engineering and AI teams. Compare platforms, infrastructure, APIs, and developer tools using verified technical evidence.

The AI Technical Vendor Intelligence product will compare scoped candidates against user-confirmed requirements, verify claims, preserve unknowns/conflicts, and require human review.

## Current working slice

A local Next.js form calls FastAPI and a small LangGraph intake graph. It validates 2–5 distinct candidates, preserves every requirement ID, and reports the number of requirement/candidate findings needed. Invalid/duplicate inputs are rejected. It performs no research, makes no model calls, and saves no data.

Protected API endpoints create/list projects and save/retrieve assessment drafts in PostgreSQL. They verify signed user JWTs and enforce project ownership. Writes and audit events commit together. The Next.js interface supports GitHub sign-in through Supabase, project creation, and saving/listing/opening read-only drafts. Sessions use server-managed HttpOnly cookies; browser JavaScript receives no tokens. Sign-in requires private configuration; anonymous scope validation remains available.

Model routing/call accounting, MCP integrations, review/checkpoint recovery, and Langfuse/OTel instrumentation remain upcoming slices. Keep this development build on loopback until the hosted security and recovery gates pass. No verdicts or vendor facts are fabricated to make the preview look complete.

## Local development

Requires Python 3.12+, uv 0.8.14, Node.js 22+, and npm 10.9.3. Dependency lockfiles are tracked. Anonymous previews and automated tests need no provider credentials. Real GitHub login needs a configured Supabase project and publishable key; no paid model service is required.

From `backend/`:

```powershell
uv sync --locked
uv run uvicorn vendor_intelligence.api:app --host 127.0.0.1 --port 8000
```

In a second terminal, from `apps/web/`:

```powershell
npm ci --ignore-scripts
npm run dev
```

Open [the local UI](http://127.0.0.1:3000). API schema: [local OpenAPI UI](http://127.0.0.1:8000/docs). The frontend proxies scope validation to the local API. `INTERNAL_API_ORIGIN` is server-controlled, read when Next.js builds; never take it from user input. Dependency install scripts are disabled by `.npmrc`; this slice needs no package lifecycle scripts.

To use private root `.env` settings with the native backend, run `uv run --env-file ../.env uvicorn vendor_intelligence.api:app --host 127.0.0.1 --port 8000` from `backend/`. Missing database/auth settings disable protected routes with 503; a missing bearer token returns 401. The preview and liveness route do not need these settings. See [manual setup](docs/manual-setup.md) and [persistent API contracts](docs/persistence-slice.md).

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

Playwright starts its own frontend on port 3000 and a test-only FastAPI/Auth fixture on port 8001; keep those ports free. It requires `uv sync --project backend --locked` first. Scope tests exercise LangGraph; signed-in tests exercise the official Supabase SDK, PKCE, the Next.js bridge, actual JWT verification, and real PostgreSQL migrations/ownership. The fixture creates a unique schema and removes it on graceful shutdown; discard the test database after the run if the process is interrupted. No live provider access or production authentication bypass is involved. Full prompt/evidence evals will be added before researcher prompts are implemented.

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
- [Owner-scoped persistence slice](docs/persistence-slice.md)
- [Browser sign-in and drafts](docs/browser-drafts-slice.md)

LangGraph orchestrates bounded reasoning steps. We start with one researcher rather than describing every graph node as an agent. Deterministic model routing and official-SDK MCP connections remain required capabilities, independent of agent count. No employer code, prompts, documents, data, or proprietary details belong in this public project.
