# Owner-scoped draft persistence

Historical implementation record: the project/draft and scope-preview APIs below are retired. See [the living plan](plan-of-action.md) for current chat behavior and the cleanup/research sequence.

Status: implemented locally after PR #1 merged; preparing review. No deployment, hosted database migration, paid usage, or model calls.

## Contract and boundaries

Add PostgreSQL projects, assessment drafts, and audit events. Persist the validated intake as a versioned JSONB aggregate initially; do not introduce evidence/finding tables before their research slice. Draft writes do not run research or advance review state.

- `POST /api/v1/projects`: create a project owned by the verified JWT subject.
- `GET /api/v1/projects`: owner-scoped list with bounded limit/offset pagination.
- `POST /api/v1/projects/{project_id}/assessments`: save a validated intake as draft revision 1.
- `GET /api/v1/projects/{project_id}/assessments`: owner-scoped paginated draft list.
- `GET /api/v1/assessments/{assessment_id}`: retrieve an owned draft and its exact intake.

All persistent routes require signed asymmetric JWTs from a configured issuer with audience `authenticated` by default, required expiry/issued-at/subject claims, and user role `authenticated`. User IDs come only from verified subjects; request bodies cannot supply an owner. No development impersonation header or fixed demo-user bypass is added. Supabase project setup and browser OAuth remain separate tasks; these endpoints are not exposed in the existing UI yet.

Wrong-owner and nonexistent resource IDs both return 404. Unauthenticated calls return 401. Missing auth/database configuration and unavailable dependencies return a generic 503, without leaking connection strings or tokens. Public liveness and scope validation continue working without those services.

Creation POSTs are non-idempotent and unsafe to retry automatically after an ambiguous response; no idempotency header is advertised. Future paid calls and execution dispatch need their own persisted intent/idempotency contracts.

Each successful write and its audit event commit in one transaction. A failed audit insert rolls back the write. Audit metadata contains IDs/counts only, not the raw intake or bearer token. Read/list operations never cross project ownership boundaries. The application database role is backend-only; direct browser table access is outside this slice.

The initial migration also enables RLS on all three application tables, revokes PUBLIC privileges, and revokes `anon`/`authenticated` grants if those roles exist. It creates no browser-access policies. The current backend database connection must use server-only table-owner credentials; a restricted hosted application role requires a later explicit policy/grant design. This protects a Supabase-exposed schema from becoming a parallel browser API. [Supabase RLS guidance](https://supabase.com/docs/guides/database/postgres/row-level-security)

## Verification plan

1. Signed token tests: valid subject, wrong issuer/audience/signature, expired or missing claims, privileged role and unsupported algorithm rejection.
2. Real PostgreSQL tests: migrate from empty database; persist/reload a draft through a new session; scope both lists and direct IDs; reject foreign-owner writes; reject invalid intake without rows; rollback a real write when audit insertion fails.
3. Migration round-trip on a disposable test database only; no destructive tests against a developer/hosted database.
4. CI starts a disposable PostgreSQL service and requires the database tests. SQLite is not a substitute and a missing required CI database must fail.
5. Existing intake/browser behavior remains compatible. No research prompts change, so no semantic-model eval is claimed or needed for this slice.

Build order: JWT verification tests/implementation → schema/migration → persistent API and access/transaction tests → Compose/CI/docs → draft PR with actual checks.
