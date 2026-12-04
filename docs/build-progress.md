# Build progress

## Authorized first slice

The user authorized building on 2026-12-04. No application deployment or paid usage is authorized. The user subsequently supplied `Saiprathap123/TechDiligence`; prepare the existing foundation as a feature branch and draft pull request, preserving its initial MIT license and README description. Use a repository-local personal GitHub noreply identity, without changing global Git configuration.

Assumptions: local development first, a bounded intake-validation slice without account setup or external model calls. Intake validation is useful across all pilot categories and does not select the pilot on the user's behalf. It neither saves an assessment nor makes vendor claims.

Tasks:

- [x] Create typed intake contracts preserving every requirement and 2–5 distinct candidates.
- [x] Exercise intake validation through LangGraph and FastAPI with meaningful rejection tests.
- [x] Add a local Next.js intake interface with success/error states and explicit research availability.
- [x] Lock dependencies; add lint/types/tests/build CI without secrets or live model calls.
- [x] Document Cloudflare fit, commands, verification results, and unfinished integration gates.

Design contract: a focused technical assessment form, plain navy/teal styling, labeled controls, visible keyboard focus, responsive layout, and a result summary. No fabricated vendor data, decorative dashboards, or enabled research controls without implementation.

Next slices: PostgreSQL persistence and ownership, LangGraph checkpoint/review recovery, deterministic model routing records and budgets, real external/internal MCP, model-provider evals, and Langfuse/OTel integration. A workflow node is not automatically an independent agent. Specialist agents require measured justification.

## Verification on 2026-12-04

- Backend: 6 tests passed; Ruff passed; strict mypy passed for the 4 source modules.
- TDD: the initial test run failed because the API module did not exist; it passed after implementation. A temporary duplicate-ID guard mutation was caught by the targeted test, then restored; the full suite passed after restoration.
- Frontend: ESLint and TypeScript passed. Production build passed; the initial sandbox run was blocked by child-process EPERM after compilation, and the process-authorized run completed.
- Browser: 3 Playwright tests passed through the real Next.js/FastAPI/LangGraph path. Covered success, duplicate-candidate validation errors, and horizontal overflow at 320/768/1024/1440px. No uncaught page errors on the success path. Desktop/mobile screenshots were visually inspected; this is not a full accessibility audit.
- Dependency checks: npm install audit reported zero known vulnerabilities; pip-audit reported no known vulnerabilities among checked dependencies. Our editable first-party package was not auditable through PyPI and was reviewed directly.
- Container configuration: `docker compose config --quiet` passed. Docker Engine is not running here; image builds and container runtime behavior remain unverified.
- CI: workflow source is prepared with pinned official Actions, read-only permissions, lockfile installs, backend/frontend quality gates and browser tests. It has not run on GitHub and branch protection is not configured because the personal repository is pending. CD credentials, delivery jobs, and deployment remain pending.
- No provider prompts, model requests, external MCP calls, database records, account setup, paid usage, commits, pushes, or publication occurred.

The initial slice is category-independent and does not close M0's real-pilot, dataset-labeling, or budget/quality-threshold decisions. The full integration spike is also pending; a running intake graph is not proof of durable research/review recovery.

## Environment and review

Workspace-local Python 3.12 and isolated dependencies were installed for verification. Node 22/npm 10.9.3 were already available. Lockfiles resolved LangGraph 1.2.25 and Next.js 16.5.0 in this session. LangGraph brings required LangChain-related transitive packages; application code does not use a LangChain agent layer. No global Git identity was changed. The initial build was left uncommitted until the user supplied the personal repository.

Reviewed contracts, route/graph boundaries, UI errors/escaping, dependency lockfiles, and CI permissions. The only observed browser test failure was an ambiguous alert locator caused by Next.js's route announcer; targeting our validation message fixed the test without changing product behavior. Hosting remains loopback-only until identity, rate/body limits, persistence, security headers/CSP, and recovery gates are implemented.

See [Cloudflare research](cloudflare-assessment.md) and [local trust boundaries](security-foundation.md). Run commands are in [README](../README.md).

## Repository handoff

The personal repository is [Saiprathap123/TechDiligence](https://github.com/Saiprathap123/TechDiligence). Base commit: `6e96ae108a6077011486c9aa175594fc9523092e`. Keep `main` unchanged while reviewing `feat/intake-foundation`. Source publication to this requested public repository is distinct from deploying the application or enabling paid services.

Read the user-linked [langchain-build-agent skill](https://github.com/langchain-ai/langchain-skills/tree/main/skills/langchain-build-agent). Its guidance preserves explicit framework constraints and supports LangGraph for deterministic sequencing/branching. No LangChain/Deep Agents application layer or global skill installation was added. The current graph path is exercised through real API/browser tests; checkpoint/review recovery remains an explicit later integration gate.
