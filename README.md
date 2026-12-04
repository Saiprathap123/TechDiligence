# TechDiligence

Evidence-driven technology evaluation for engineering and AI teams. Compare platforms, infrastructure, APIs, and developer tools using verified technical evidence.

The AI Technical Vendor Intelligence product will compare scoped candidates against user-confirmed requirements, verify claims, preserve unknowns/conflicts, and require human review.

## Current working slice

A local Next.js form calls FastAPI and a small LangGraph intake graph. It validates 2–5 distinct candidates, preserves every requirement ID, and reports the number of requirement/candidate findings needed. Invalid/duplicate inputs are rejected. It performs no research, makes no model calls, and saves no data.

PostgreSQL persistence, authentication, real model routing/call accounting, MCP integrations, review/checkpoint recovery, and Langfuse/OTel instrumentation are upcoming slices. Do not expose this unauthenticated foundation as a hosted product. No verdicts or vendor facts are fabricated to make the preview look complete.

## Local development

Requires Python 3.12+, uv 0.8.14, Node.js 22+, and npm 10.9.3. Dependency lockfiles are tracked. No API keys or paid services are required for this slice.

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

If uv's default cache is unavailable in a restricted environment, point `UV_CACHE_DIR` to an ignored workspace directory. The build session installed a workspace-local Python under `.tools/python`; that toolchain is not part of the source repository.

## Checks

From `backend/`:

```powershell
uv run pytest -q
uv run ruff check .
uv run mypy src
uv run pip-audit --local
```

From `apps/web/`:

```powershell
npm run lint
npm run typecheck
npm run build
npm audit --audit-level=high
```

For browser tests, keep the backend running, then run from `apps/web/`:

```powershell
npx playwright install chromium
npm run test:e2e
```

Playwright starts the frontend and tests actual Next.js → FastAPI → LangGraph requests. No live provider access is involved. Tests use synthetic candidate names and requirements. Full prompt/evidence evals will be added before researcher prompts are implemented.

## Containers

```powershell
docker compose up --build
```

Both ports bind to loopback. This initial configuration runs only the working web/API slice. PostgreSQL and an independent research worker will be added with their first persisted workflow; no unused database is presented as integrated. Docker Engine must be running. Container execution is a separate check from local tests.

## CI/CD

The initial GitHub Actions workflow checks backend tests/lint/types, frontend lint/types/build, lockfile audit, and the real local browser path. It has read-only repository permissions, pinned Actions, and no deployment/provider secrets. The source repository is [Saiprathap123/TechDiligence](https://github.com/Saiprathap123/TechDiligence); checks run on pull requests and pushes to main. Repository branch protection must be configured separately. Delivery automation follows once a hosting target, credentials, and smoke/rollback checks exist; no application is automatically deployed now.

## Architecture and plans

- [Plan of action](docs/plan-of-action.md)
- [Product specification](docs/spec.md)
- [Milestones](docs/milestones.md)
- [Free-tier and CI/CD research](docs/free-tier-and-ci-cd-plan.md)
- [Cloudflare assessment](docs/cloudflare-assessment.md)
- [Build progress and verification](docs/build-progress.md)

LangGraph orchestrates bounded reasoning steps. We start with one researcher rather than describing every graph node as an agent. Deterministic model routing and official-SDK MCP connections remain required capabilities, independent of agent count. No employer code, prompts, documents, data, or proprietary details belong in this public project.
