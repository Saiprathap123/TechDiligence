# Product specification: initial release

Date: 2026-12-04
Status: target design; initial local intake validation is implemented under the user's 2026-12-04 build authorization. Remaining capabilities are proposed, not implemented. See [build progress](build-progress.md). Open decisions remain explicit in [the action plan](plan-of-action.md#13-open-decisions-and-next-action).

Interaction update (2026-12-05): the [chat-first platform plan](chat-first-platform-plan.md) supersedes the project/create/save and separate-scope user flow below. Scope becomes internal agent state. Sign-in is optional, guest activity is not durably retained, and signed-in activity/history is automatic. Evidence, verification, budgets, ownership, and human-review invariants remain required.

## Objective and capability boundaries

Deliver one complete evidence-backed technical assessment, while representing a broader application and its future linked decisions. The initial pilot category and first entry point remain open.

| Capability id | Responsibility | Depends on |
|---|---|---|
| project-context | Ownership, application profile, requirements, decisions, candidates | Identity/access boundary |
| evidence | Source acquisition, retention policy, provenance, freshness | project-context |
| assessment | One-researcher workflow, findings, budgets, routing | project-context, evidence |
| verification | Reference/coverage checks and claim support | assessment |
| recommendation-review | Comparison, synthesis, reviewer decisions, exports | verification |

Infrastructure concerns (audit, identity, tracing, job dispatch) support these modules; they do not become additional research agents. Review these proposed boundaries before module-level implementation tasks.

## Framework and execution boundary

LangGraph is the confirmed orchestration framework. Validate its integration through the [chosen-stack spike](decisions/0001-framework-spike-plan.md). Express requirement confirmation, research, verification, gap detection, bounded re-research, comparison, review, and finalization as explicit transitions. Agents perform bounded reasoning inside those steps. Plain Python/provider SDKs perform model calls; Pydantic validates contracts. Do not introduce a direct LangChain application layer in the initial stack. Required transitive dependencies must be inspected separately.

Every external model/tool call passes through policy enforcement for routing, permissions, budgets, timeout/retry accounting, structured output validation, and trace context. The harness wraps calls from graph steps; it is not a second orchestration engine or a final stage after the graph. Framework checkpoints do not replace business evidence, review records, or PostgreSQL audit events. Use Langfuse plus OpenTelemetry for traces, PostgreSQL for product/audit records and separate checkpoint tables, FastAPI for the API, and Next.js for the web UI. No Agno comparison is required.

## User flow

1. Authenticate and create/select an owned project.
2. Choose new application, named comparison, or existing-stack assessment.
3. Enter application purpose, stack, workload, budget, privacy/security needs, deployment, integrations, and known pain points. Distinguish confirmed inputs from assumptions.
4. Review the decision map and requirement interpretation. Confirm hard constraints, preferences, weights, and scoped candidates. Preserve links to the original input text so requirements cannot silently disappear.
5. Review assessment scope and approved spending cap. Start a versioned run.
6. Follow progress, source failures, budget consumption, and cancellation state.
7. Inspect the comparison matrix, evidence panel, verification issues, cost assumptions, unknowns, and conflicts.
8. Request bounded re-research or requirement correction; create a new revision where appropriate.
9. Review a provisional recommendation. Accept, reject, or request changes with an audit record.
10. Export/view the accepted revision and its evidence as of the assessment date. Subsequent changes do not retain acceptance automatically.

## Assessment lifecycle

```text
draft → clarifying → ready → queued → researching → verifying
verifying → synthesizing → awaiting_review → accepted
awaiting_review → changes_requested → ready (new revision)
awaiting_review → rejected
researching/verifying → researching (explicit bounded re-research)
active states → failed | cancelled | budget_exhausted
```

Invariants: readiness requires confirmed scope and budgets; finalization requires complete applicable-pair coverage; only an authorized reviewer accepts; active stages have timeouts; retries and re-research consume the same assessment budget. Failure/budget exhaustion can expose partial findings but never an accepted complete report. Recovery resumes the persisted run with idempotent effects and an execution lease. Report lifecycle and job delivery state remain separate.

## Models

All records use stable IDs, project/assessment scope as appropriate, UTC timestamps, and schema versions. Historical records retain the versions that produced them. These are conceptual contracts, not database migrations or application code.

### Project and application profile

Project: owner_id, name, created_at. ApplicationProfile: project_id, revision, entry_point, purpose, user_confirmed_stack, workload, deployment constraints, cost inputs, pain points, input provenance, unresolved assumptions. Public URLs are inputs, not proof of internals. No confidential employer materials are permitted in this public project.

### Decision and requirement

Decision: category_id, question, candidate_ids, dependencies, selected scope, current_candidate_id where applicable. Requirement: id, original_text_reference, normalized_statement, acceptance_criterion, hard_constraint_or_preference, weight, applicable_decision_ids, workload/edition/region qualifiers, confirmation_state, revision. Split compound requirements with explicit parent links; preserve traceability. Resolve ambiguous applicability with the user before running.

### Vendor and candidate

Vendor: id, canonical_name, official_domains, official_repository_links. Candidate: id, vendor_id where applicable, product/framework/model name, version or as-of date, edition, deployment_mode, region, hosting configuration, category_id. Vendor brand alone is insufficient to define the evaluated configuration. Open-source projects may have maintainers rather than a commercial vendor.

### Evidence

Evidence: id, candidate_id, source_url, canonical_url, source_type, publisher, title, supporting_excerpt, excerpt_locator, retrieved_at, source_published_at nullable, source_updated_at nullable, content_hash, artifact_reference nullable, collection_method, source_tier, rights/retention_status, applicable_version/edition, freshness_policy_version, stale_at, retrieval_status.

Supporting excerpts must match retained source material. Preserve publication and update dates separately when known. Unknown dates remain null. Store copies only when terms permit; otherwise record allowed metadata/excerpts and the resulting reproducibility limitation. Multiple evidence records preserve changed source versions. Search snippets are discovery material and cannot replace source inspection for important claims.

### Finding

Finding: id, assessment_revision, requirement_id, candidate_id (resolves vendor_id), claim, verdict, evidence_links[], research_attempts[], rationale, assumptions[], derived_confidence, confidence_policy_version, verification_status, verifier_reason, generated_at.

Evidence links include evidence_id, relation (supports/contradicts/context), and relevant excerpt/locator. This supports multiple sources and both sides of a conflict while exposing the required source URL/type/excerpt/dates in report views. A finding with verdict unknown may have no supporting evidence; record the attempted research and reason. Never fabricate a source to fill a required field.

Verdicts:

- `met`: suitable evidence supports the scoped acceptance criterion.
- `unmet`: suitable evidence establishes failure against that criterion.
- `unknown`: evidence is missing, stale, ambiguous, blocked, or insufficiently verified.
- `conflicting`: relevant evidence disagrees; preserve each side and the unresolved issue.

Do not add `conditional` as a fifth verdict. Clarify the condition in the requirement scope or leave the result unknown until it can be resolved. Determine confidence from source suitability/tier, verifier outcome, and evidence age using a versioned deterministic policy. The policy and age limits must be approved before pilot labeling; this specification does not invent calibrated probabilities.

### Verification

Verification: id, finding_revision_id, method, verifier/model/prompt version where used, checked_evidence_ids and hashes, checks[], result (supported/unsupported/ambiguous/conflicting/error), reason, checked_at, re_research_request nullable.

Checks include valid references, accessible permitted artifacts, excerpt matching, source suitability, freshness, requirement applicability, numerical reconciliation, and semantic support. Distinguish source accessibility from truth or entailment. Missing/stale support cannot pass verification merely because a URL exists. Preserve earlier verification attempts.

### Recommendation

Recommendation: id, assessment_revision, status (provisional/accepted/rejected/superseded), candidate eligibility, requirement_matrix_reference, user_weights_version, rationale, evidence-linked claims, unknowns/conflicts, hard_constraint_failures, cost_scenarios, compatibility_findings, alternatives, proposed_actions, migration_assumptions, next_validation_steps, generated_at.

Do not introduce a universal vendor score. A transparent user-weighted summary may compare preferences only after hard-constraint eligibility is shown. Show unresolved weight/coverage; do not normalize unknowns into positive support. If evidence cannot support a winner, recommend further investigation or a shortlist. An existing-stack report may recommend no change when evidence supports retaining it, or investigation when evidence is insufficient.

### Human review

Review: id, reviewer_id, report_revision_id, evidence_set_hash, decision (accept/reject/request_changes), comment, created_at. Review screens expose claims, evidence, caveats, and verification failures before acceptance. Unsupported critical claims block a recommendation from being presented as fully supported; a reviewer can acknowledge uncertainty but cannot rewrite missing evidence into a verified fact. Store reviewer corrections as new attributed records.

### Execution records

Persist AssessmentRun, ModelRoutingDecision, ModelCallUsage, ToolCall, BudgetReservation, WorkflowCheckpointReference, AuditEvent, and Dataset/EvalRun records. Correlate them by run/call/trace IDs. PostgreSQL audit events remain separate from exported traces. All provider attempts, retries, fallbacks, and paid tools count toward the applicable budget. Authorization applies to REST, MCP, exports, evidence artifacts, and event streams.

## Reliability and security acceptance criteria

Free-credit operating mode: default new cash allowance to zero; use authorized free quotas/credits, track expiry and usage, and never upgrade or fall back to paid access silently. Exhaustion stops/defers the run visibly. Log resource usage even when cash cost is zero. Use only public/synthetic non-sensitive model inputs in the proposed unpaid-model pilot until provider terms and customer privacy requirements support more.

- Every original confirmed requirement maps to a decision and every applicable candidate pair has exactly one current verdict.
- Important asserted facts resolve to suitable, versioned evidence and pass verification; unavailable support remains visible as unknown or a re-verification block.
- Conflict fixtures preserve both sources; absence-of-documentation fixtures do not produce unmet without negative evidence.
- Price calculations use explicit units, workload assumptions, currency, region, date, and deterministic arithmetic; missing inputs yield scenarios or unknown estimates.
- Budget reservations and concurrency controls reject calls exceeding available allowance; cancellations and restarts do not duplicate paid calls through uncontrolled retries.
- Prompt injection cannot expand tool permissions or alter requirements; fetches cannot access private networks or cloud metadata endpoints.
- One user's IDs cannot retrieve or mutate another user's records, artifacts, or review state.
- Only explicit review can accept a report; acceptance binds to its revision and is invalidated by changed content.
- Trace redaction excludes credentials and sensitive evidence by default; no provider keys reach the browser.

## UI and delivery acceptance criteria

Responsive intake, explicit scope/budget confirmation, progress/cancel behavior, keyboard-accessible matrix/evidence panels, review actions, and export must work through the same authenticated API. Do not imply all categories are validated. Show dates, source limits, research-versus-measurement distinctions, and partial-run state.

No application commands currently exist. After stack approval, add documented executable install/dev/build/type/lint/test/eval commands with pinned dependencies. Use typed interfaces, structured outputs, small reviewable changes, meaningful tests, and evals for every prompt change. Do not add placeholder commands that appear runnable now.

GitHub Actions CI/CD is required from the first scaffold. Deterministic PR checks use isolated PostgreSQL and replayed evidence; prompt quality requires a trusted, quota-bounded real-model eval before merge. Deploy only after required checks, keep secrets out of untrusted PRs, smoke-test the deployed revision, and support rollback. The target is a personal, non-commercial demo. Free hosting does not waive recovery or worker availability disclosure. See the [service and pipeline plan](free-tier-and-ci-cd-plan.md).

## Deferred

Automatic URL/SDK profiling, private connectors, buyer-test execution, autonomous migration, specialist researchers, and complete whole-stack assessment are follow-up capabilities. They retain the same evidence and approval rules. Proposed architecture, task sequence, reference limitations, and open decisions are maintained in [the action plan](plan-of-action.md) and [milestones](milestones.md).

## Change history

- 2026-12-04: Recorded LangGraph as primary candidate and clarified that the thin harness enforces policy on graph calls rather than adding another workflow layer.


- 2026-12-04: Recorded the confirmed core stack and removed the Agno comparison and direct LangChain layer from the active plan.

- 2026-12-04: Added confirmed free-credit and CI/CD direction, personal non-commercial demo scope, proposed service choices, and documented hosted-worker limits.
