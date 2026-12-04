# Initial local slice: trust boundaries

The initial preview is loopback-only and does not persist data. The next backend slice adds owner-scoped PostgreSQL drafts and asymmetric JWT verification, with missing configuration failing closed. Browser login, provider keys, research tools, and outbound evidence fetching remain absent. Do not publish this as a multi-user service yet. Docker published ports bind to loopback.

The browser submits untrusted title/candidate/requirement strings. FastAPI/Pydantic rejects extra fields, duplicate identifiers/candidates, empty content, and field/list sizes outside the contract. The LangGraph intake node calculates coverage only; it does not execute user instructions. React renders strings as text. The server-controlled API proxy destination is configuration, never request data.

Assets to protect in later slices are ownership/session data, retained evidence, audit history, provider credentials, and free credits. Before hosted intake or persistence, add verified identity, resource ownership, request body/rate limits, a deployment CSP, safe error policy, and audit records. Before fetching, enforce URL/network boundaries. Before model calls, persist routing and budget reservations, validate structured output, and block unauthorized fallback.

Dependency installs use lockfiles; npm lifecycle scripts are disabled. CI receives no provider/deployment secrets. Actions are pinned to official commit IDs, checkout credentials are not persisted, and repository permissions are read-only. A first-party editable package cannot be vulnerability-audited through PyPI; review its source and tests directly.

No telemetry keys are configured. Development/CI set LangSmith tracing false; Langfuse/OTel integration is a future slice with redacted payloads. Do not turn on ambient provider tracing using a global work account.

Persistent routes verify issuer, audience, signature, expiry, issued-at, UUID subject, and user role. They ignore client-supplied ownership headers and forbid ownership fields in request bodies. A backend-only database connection enforces ownership in queries, with wrong-owner/nonexistent IDs returning the same 404. Audit and business writes are transactional. RLS and revoked browser grants close direct table access; a restricted production database-role design is still required before hosted release.
