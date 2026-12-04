# Free-tier development, hosting, and CI/CD plan

Date checked: 2026-12-04 (Asia/Calcutta)
Status: proposed service choices; free-credit preference and CI/CD requirement confirmed by the user. No accounts, infrastructure, credentials, or workflow files have been created.

Usage clarification confirmed by the user: the first hosted version is a personal, non-commercial portfolio demo. Vercel Hobby is therefore the proposed frontend option within its usage limits; a later commercial/studio use requires a fresh plan/terms check.

## Spending policy

Start with official free tiers or legitimately issued credits. Default new cash-spend allowance to zero unless the user explicitly approves a paid option. Free-tier capacity is not unlimited: retain token, request, time, step, concurrency, and daily usage budgets. Trial credits have expiry dates and account/region eligibility; none has been confirmed in the user's accounts.

Maintain separate ledger fields for list-price-equivalent usage, credits consumed, estimated cash charge, and the source/time of the pricing record. A zero cash charge does not mean zero resource usage. Disable automatic paid fallback and automatic upgrade. Stop or defer when a quota is exhausted. Do not rotate accounts or keys to evade provider limits. A provider budget alert alone is not assumed to be a hard spending cap.

## Model access recommendation

Start by testing a currently free-eligible Gemini Developer API model through Google's official SDK, with an exact model ID selected only after account eligibility and structured-output/tool requirements are checked. Google's published pricing includes free access to certain models; rate limits vary by model/project. No exact free quota or promotional credit is promised here. [Pricing](https://ai.google.dev/gemini-api/docs/pricing), [rate limits](https://ai.google.dev/gemini-api/docs/rate-limits)

For this public-project pilot, submit only public vendor evidence and synthetic/non-sensitive requirement scenarios. Google's unpaid-service terms describe use of submitted content/responses for product improvement and possible human review, and instruct users not to submit sensitive, confidential, or personal information. Account and regional exceptions must be checked before use; this is not a suitable default for private customer architecture. [Terms](https://ai.google.dev/gemini-api/terms)

Evaluate extraction and verification on the same permitted corpus before selecting the exact model. Introduce a second model class when free quota and eval results support it; do not add a second provider merely to satisfy a diagram. No new provider is a silent fallback. Every attempted call still has a persisted routing decision, exact model/provider, usage accounting, and bounded retry policy.

### User-supplied model-access repositories

These repositories were inspected as untrusted reference material. No software was installed or executed. Provider availability and permissions require official upstream confirmation; repository claims do not establish them.

| Repository | Existence, license, activity | Disposition |
|---|---|---|
| [tashfeenahmed/freellmapi](https://github.com/tashfeenahmed/freellmapi) | Public; [MIT license](https://github.com/tashfeenahmed/freellmapi/blob/main/LICENSE). Cached [commit history](https://github.com/tashfeenahmed/freellmapi/commits/main/) shows September 2026 activity, including a September 7 release; current HEAD freshness remains unconfirmed. | Keep as a provider-discovery/quota-design reference. README describes personal experimentation and automatic routing/failover. Those defaults need reconciliation with persisted explicit routing and no silent fallbacks; do not adopt as the runtime gateway now. |
| [Ebony-Vinyl/dsh-our-free-model](https://github.com/Ebony-Vinyl/dsh-our-free-model) | Public; own code identified as MIT, with mixed third-party notices including GPL/AGPL in the [bundled license](https://github.com/Ebony-Vinyl/dsh-our-free-model/blob/main/LICENSE). Commit history retrieval failed; README contains an October 2026 update marker, which is not proof of recent code maintenance. | Hold outside implementation shortlist. It is a DSH client/plugin using upstream gateways, not a guaranteed free model service for our backend. Upstream terms, access rights, data handling, availability, model identity, and component-level license obligations remain unverified. |

Do not infer wrongdoing from keyless access or infer safety from popularity. If reconsidering either dependency, pin a commit, inspect relevant code and outbound requests, confirm upstream API authorization and use terms, test structured output/model identity, and reconcile all gateway retries with our execution policy. MIT software licensing does not grant rights to third-party APIs.

## Authentication, database, and storage

Recommend Supabase Free for the initial hosted pilot: one account/service can supply PostgreSQL, Auth, and private artifact storage. Published free-plan allowances currently include 50,000 monthly active users, a 500 MB database, 1 GB file storage, and up to two active projects. Free projects pause after a week of inactivity. These are shared capacity constraints, not a claim of production availability. [Pricing](https://supabase.com/pricing)

Start with GitHub sign-in through Supabase Auth to avoid adding an email-delivery service to the pilot. Configure redirects for approved local/hosted origins. FastAPI must validate issuer/audience/signature/expiry and authorize ownership of each resource; identity alone is not access control. Keep privileged service credentials on the server. Use server-managed secure sessions for the browser path, and design any API/MCP token boundary explicitly. [GitHub sign-in](https://supabase.com/docs/guides/auth/social-login/auth-github)

Use SQLAlchemy/Alembic for our application schema; keep application, auth-managed, checkpoint, and audit concerns separate. Prefer backend access rather than exposing product tables directly. If any table is browser-accessible, require appropriate database policies as well. Validate connection/pooler compatibility with migrations and LangGraph checkpointing during the integration spike.

Export encrypted backups to private off-site storage and test restoration. Supabase recommends regular off-site exports for free projects; do not assume the paid backup features apply. Database dumps do not replace backing up artifact objects. CI artifacts must never contain database dumps, user evidence, or auth data. [Backup documentation](https://supabase.com/docs/guides/platform/backups)

## Hosting recommendation and limits

The simplest honest zero-cash starting point is local Docker Compose for Next.js, FastAPI, and a separate LangGraph worker. Optional hosted Supabase and Langfuse remain quota-limited external services. This runs the complete development flow while preserving the intended process boundaries; local compute/network costs still exist.

| Component | Proposed development/demo option | Limits and next gate |
|---|---|---|
| Next.js frontend | Vercel Hobby, conditional on usage eligibility | The pricing page describes personal, non-commercial use. Confirm demo versus studio/client use before selecting; public repository status alone does not establish eligibility. [Pricing](https://vercel.com/pricing), [terms](https://vercel.com/legal/terms) |
| FastAPI | Local first; Render Free as an optional hosted API demo | Free web services sleep after 15 minutes idle and have ephemeral disk. Its free service types do not include a separate background worker. Do not treat it as a proven always-on research worker or use traffic pings to defeat sleep. [Free service documentation](https://render.com/docs/free) |
| LangGraph worker | Local process during development/operated demos | Hosted independent worker is still unresolved under the zero-cash constraint. A hosted frontend must show worker availability and queue state; local execution is not a continuously available public service. |
| PostgreSQL/Auth/artifacts | Supabase Free | Quotas, inactivity pause, and backup responsibilities apply; see above. |
| Observability | Langfuse Cloud Hobby plus OTel instrumentation | Published free allowance: 50k units/month, two users, 30 days data access. Units are not synonymous with assessments or model calls. Keep long-lived audit/eval summaries in our database/repository as appropriate. [Pricing](https://langfuse.com/pricing) |

Render also documents expiring free PostgreSQL instances; use the separately chosen PostgreSQL service rather than relying on that as durable evidence storage. Free API plans may have outbound-traffic/build limits and suspension behavior. Recheck plan settings before deployment; adding a payment method can change overage behavior. [Render limits](https://render.com/docs/free)

Hugging Face Spaces is another demo-hosting candidate, but free hardware also sleeps; it does not establish an always-on worker solution. No infrastructure change is selected on that basis. [Lifecycle documentation](https://huggingface.co/docs/hub/spaces-overview)

Do not silently merge API and worker lifecycles to fit a free web plan. If a combined single-instance demo is desired later, specify durable dispatch, wake/resume, cancellation, concurrency, and crash recovery and test those limits before adopting it. The full-product target remains; free demo constraints must be visible rather than removed from acceptance criteria.

Search discovery also needs an eligible free quota or a bounded user-supplied source list. Direct public-page fetching is not a substitute for a verified search-service allowance, and neither bypasses site terms or robots restrictions.

## CI/CD from the first scaffold

Use GitHub Actions on standard hosted Linux runners in the public repository. GitHub documents standard public-repository runners as free; larger runners and artifact/cache storage have separate billing rules. Set short artifact retention and keep only non-sensitive test summaries. GitHub Actions is CI/CD, not the application worker. [Billing documentation](https://docs.github.com/en/billing/concepts/product-billing/github-actions)

### Pull-request checks

1. Install pinned Python/Node dependencies from lockfiles with caches scoped appropriately.
2. Run frontend lint/type checks and backend Ruff/type checks.
3. Run unit tests and real-PostgreSQL integration tests with an ephemeral CI database and test-only credentials.
4. Verify migrations from an empty database and a prior supported schema.
5. Build the Next.js app and backend image; run the critical Playwright intake/evidence/review path against replayed research.
6. Run deterministic frozen-corpus checks: required fields, coverage, evidence references/excerpts, conflicts, budgets, permission boundaries, and review gating.
7. Scan secrets and dependency vulnerabilities; review findings rather than suppressing checks.
8. Require a successful aggregate check before merging; apply branch/ruleset protections where the repository plan supports them.

Untrusted fork pull requests receive no provider or deployment secrets. Do not run untrusted checkout code under `pull_request_target` with secrets. Pin third-party Actions to reviewed full commit SHAs, grant minimal permissions, and cancel superseded CI runs.

### Model evaluations

Offline replay is sufficient for deterministic controls but not for proving a prompt's semantic quality. Every prompt/model-policy change requires an actual versioned semantic eval against approved frozen cases before merge. Run trusted live-provider evals with a separately bounded free quota/credit allowance; link the result to the exact commit, prompt/model versions, and dataset hash. If quota is unavailable, the prompt change waits; do not substitute a mock and claim it passed. Routine unrelated PR checks need no live model key.

### Delivery

After required checks pass on a trusted main-branch commit, build an immutable image/artifact tagged by commit SHA. Deploy a demo/preview only within the chosen plan and trusted credential boundary; previews must not receive production evidence or privileged keys. Run migration checks, health checks, and a synthetic end-to-end smoke test. Serialize deployments and run migrations once with an appropriate database lock.

Deploy through GitHub Actions or a host integration explicitly configured to wait for the required checks. A host's default deploy-on-push is not assumed to wait for unrelated CI. Run trusted post-deploy smoke checks, record the deployed SHA, and preserve the previous artifact for rollback. Database changes need backward-compatible migration strategy; rolling back a container does not reverse a database migration safely.

Initial publication remains subject to the user's existing approval gate. After the target and workflow are approved, routine automated delivery can follow that agreed policy. Do not create duplicate paid staging environments merely to imitate an enterprise pipeline: use isolated CI databases and a limited demo target, stating what staging validation is absent.

## Next decisions and acceptance

- Personal non-commercial demo is confirmed; use Vercel Hobby as the proposed frontend target and recheck plan eligibility if the purpose changes.
- Confirm accessible official free provider account/model and its data terms; no credentials should be pasted into chat or committed.
- Confirm Supabase plus GitHub sign-in and Langfuse Cloud Hobby as service choices.
- Select the hosted worker approach after the local integration passes; do not promise a zero-cost continuously available product before this is resolved.
- Approve the plan before application scaffolding, workflow YAML, external account setup, or deployment.

Done when the demo completes an assessment using official permitted free access, all cash-spend paths are disabled or bounded by approved credits, quota exhaustion stops visibly, authentication/ownership tests pass, PR gates block failures, and a trusted deployment plus rollback and recovery are demonstrated. Free-tier limits remain documented and observable.
