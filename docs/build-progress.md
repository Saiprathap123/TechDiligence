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

## Second slice: owner-scoped PostgreSQL drafts

After the user merged PR #1, synced `main` at `fe17a9c` and created `feat/persist-assessment-drafts`. Added signed JWT verification, project/draft create/list/read APIs, SQLAlchemy records, an Alembic migration, transactional audit events, bounded list pagination, and generic unavailable/not-found responses. Drafts retain the validated requirement/candidate aggregate as versioned JSONB; no research or paid calls run on save.

Protected routes derive owner identity from the verified JWT subject. ES256/RS256 signatures, issuer, audience, expiry, issued-at, UUID subject, and authenticated-user role are checked. Missing configuration fails closed; no impersonation header or demo-user bypass was added. Browser OAuth and save/reload controls remain the next UI slice.

The initial migration enables RLS, revokes PUBLIC privileges and existing Supabase browser-role grants on the three application tables, and defines no direct browser-access policies. Current backend connections use server-only table-owner credentials; hosted least-privilege role design remains a release gate. No hosted database migrations were performed.

Verification:

- 29 tests passed, including real PostgreSQL migration round-trip, save/reload through fresh sessions, ownership denial, list isolation/pagination, invalid-input rejection, and rollback of project/draft writes when an audit insert fails.
- A new RLS test failed before the migration guard was added, then passed. Synthetic browser roles/default grants in the isolated test container exercise the revoke path.
- Strict mypy passed for all 10 source modules; Ruff passed. The dependency audit reported no known vulnerabilities in checked packages; the editable first-party package remains outside the PyPI audit.
- Backend Linux image built successfully. A fresh isolated database passed image-based migration, metadata consistency, RLS, liveness, and unauthenticated-write smoke checks. Full web/database Compose execution was not claimed.
- Compose configuration validates with a generated private password. CI now provisions its own isolated PostgreSQL with generated masked credentials and requires the database tests; remote results belong in the new PR.

The supplied public Supabase Project URL was used to configure only the ignored local JWT issuer and inspect public JWKS metadata (ES256). No database password, OAuth secret, privileged key, hosted connection, or model credential was supplied or added to source. [Manual setup](manual-setup.md) covers the user's personal account tasks.

Next: complete review/CI for this slice, then add Supabase browser sign-in and authorized save/reload UI. Durable graph review/checkpoint recovery, routing budgets/decisions, MCP, and research remain subsequent slices. The real pilot and labeled evidence corpus are still open decisions.

### PostgreSQL readiness correction

CI job `145220477598` failed before the tests: its socket probe accepted the Docker image's temporary initialization server, and the following setup SQL reached that server during shutdown. The socket was inside the container, not a separate runner database. CI readiness and setup SQL now explicitly use TCP at `127.0.0.1:5432`; setup receives its generated password through the environment. Compose uses the same TCP readiness rule.

A disposable cold-start regression with a delayed initialization script reproduced premature socket readiness while TCP remained unavailable. Waiting for TCP then running authenticated browser-role setup succeeded, and Compose configuration validated. The test container and its volume were removed afterward. Remote CI confirmation is recorded in PR #2.

## Third slice: browser sign-in and drafts (2026-12-05)

PR #2 was merged; this slice starts from `eeb5dac` on `feat/browser-auth-drafts`. Added official Supabase SSR/client SDKs (MIT), per-request server-managed sessions, GitHub PKCE start/callback, local sign-out, and a session status endpoint. Tokens remain in HttpOnly, SameSite=Lax cookies, Secure on HTTPS. The browser has no Supabase client, localStorage token, or service key. Sign-in starts with a same-origin fetch so the existing no-referrer policy does not make a native form POST fail origin validation.

The Next.js workspace bridge forwards only allowed project/draft routes, with origin checks for writes, JSON/body/pagination validation, private no-store responses, and explicit request timeouts. Supabase `getUser()` checks identity before forwarding the access token; FastAPI independently verifies the JWT and ownership. No automatic application retries were added. Development access logs omit callback query strings.

The interface supports project creation/selection, bounded list pagination, saving new immutable drafts, list reload, read-only draft detail, and sign-out. Original requirement IDs and hard-constraint/preference flags remain visible. Failed or ambiguous writes never display an unconfirmed success or automatically retry. Anonymous scope validation remains available.

Browser validation uses a test-only local Auth fixture with PKCE challenges and signed synthetic JWTs, the real Next.js/SDK/FastAPI path, and migrations in a unique schema in disposable PostgreSQL. Production code has no fixture endpoints or verifier override. Tests cover save/reload, owner isolation including direct IDs, metadata preservation, refresh inside the SDK's expiry window, sign-out, missing-verifier callbacks, origin/path/pagination/body rejection, failed saves, and responsive screens. Final check results are recorded in the PR; actual hosted GitHub login still needs the user's private manual setup.

Native Next.js configuration is documented in `apps/web/.env.example`; Compose accepts the same server-only settings through root `.env`. No hosted account settings, database migrations, application deployment, model calls, or paid services were changed. The next integration slice is durable LangGraph checkpoint/review recovery; pilot, evidence-corpus, and execution-budget decisions remain open before live research.

## Sign-in input recovery fix (2026-12-05)

The user completed real GitHub sign-in and reported that the OAuth page reload erased a previously validated, unsaved scope. A browser regression reproduced the exact failure (the title returned empty after successful sign-in). Added bounded, single-use, tab-scoped recovery of raw form fields immediately before OAuth navigation. Recovery preserves whitespace, blank lines, the selected entry point, and incomplete inputs; it never restores a validation claim or marks a scope saved. Storage failure stops navigation with actionable feedback. Invalid/expired snapshots are discarded; tokens remain in HttpOnly cookies.

Regression tests cover successful/cancelled sign-in, exact field recovery, missing storage, consumed snapshots, and malformed/expired/wrong-type data. Tests can use a separate local origin so the user's running app and database remain available. Check results belong in the fix PR. No original lost text was reconstructed or claimed recovered.

## Chat-first direction (2026-12-05)

The user superseded the manual project/save workflow with an agentic chat experience, optional sign-in, real streamed processing updates, and automatic history/activity only for signed-in users. Scope is internal structured state rather than a required form step. [The revised plan](chat-first-platform-plan.md) records guest privacy/recovery limits, live event contracts, runtime/storage/observability boundaries, and the delivery sequence. Groq free quota is the first confirmed model-provider direction; exact model and bounded usage remain implementation decisions.

An unfinished automatic-form-history spike was archived under ignored `.cache/automatic-history-spike` and its application changes were restored. Its database tests ran only in a disposable schema/container; no new migration was applied to the user's database. The production baseline remains the previous prototype. No chat/worker/streaming/model integration or Langfuse export is claimed implemented by this planning update. The locally explored Langfuse dependency was not retained in the repository's dependency manifests.
