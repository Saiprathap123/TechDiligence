# Milestones

Date: 2026-12-04
Status: proposed. Approval of this document is distinct from implementing it. Tasks will be split into small reviewable slices before each milestone begins.

Cross-milestone constraint: official free quotas/legitimate credits first, default zero new cash spending, no automatic paid upgrades/fallbacks. GitHub Actions CI/CD is required from the first scaffold. The hosted target is a personal, non-commercial demo. See the [service/pipeline plan](free-tier-and-ci-cd-plan.md). Local end-to-end execution and always-available hosting are separate capabilities; the zero-cost hosted worker remains unresolved.

## M0 — Product, evidence, and evaluation design

- Objective: validate a useful decision and define what counts as supported evidence.
- Deliverables: approved brief/spec/plan; pilot category and two scoped candidates; hand-completed comparison; source/freshness/confidence policy; dataset permissions and labeled development/held-out cases; spending and quality targets.
- Dependencies: user's scenario, pilot, budgets, and labeling decisions.
- Tests/evals: manually audit requirement coverage, evidence support, conflicts, unknowns, and source permissions; get feedback from available target engineering users. Five engineering leads is a proposed validation target, not a completed interview or imposed requirement.
- Done when: pilot and schemas are approved, every manual comparison claim is traceable or unknown, labels and thresholds are versioned, and documented user feedback supports proceeding. If access to reviewers is limited, record that validation risk explicitly.

## M1 — Chosen-stack integration validation

- Objective: validate the confirmed LangGraph stack against reliability and integration requirements.
- Deliverables: LangGraph/PostgreSQL checkpointing experiment, minimal FastAPI invocation, real fetch/MCP integration, harness budget enforcement, Langfuse/OTel traces, failure/recovery results, and a dated validation record.
- Dependencies: M0 contracts and approved call allowance; verified external MCP and SDK compatibility.
- Tests/evals: [ADR 0001](decisions/0001-framework-spike-plan.md), including budgets, permissions, crash recovery, review resume, and repeated fixtures.
- Done when: the confirmed integration passes restart/resume, bounded execution, permissions, structured output, MCP, review, and tracing gates; failed or incomplete gates remain explicit blockers for affected work. No Agno comparison or direct LangChain application layer is required.

## M2 — Approved product foundation and intake

- Objective: turn confirmed user context into a durable assessment draft.
- Deliverables: approved scaffold, Git setup, local Compose, API/web, identity boundary, PostgreSQL migrations, project ownership, requirements/candidate intake, worker dispatch skeleton, redacted trace correlation, initial CI.
- Dependencies: explicit scaffolding approval; M0 and M1; deployment/identity direction.
- Tests/evals: draft creation/read/update through browser and API; cross-owner access denial; compound requirement preservation; schema migration on empty database; durable job handoff; secret scanning.
- Done when: a user can create a confirmed bounded draft, another user cannot access it, local checks are documented and pass, and no live research starts without scope and cap.

## M3 — Single researcher

- Objective: research one candidate against the confirmed requirements.
- Deliverables: controlled search/fetch, evidence persistence, one researcher, structured findings, source freshness flags, minimum deterministic routing, cost reservations, explicit failures/cancellation, progress UI. Consume approved external MCP read tools for relevant evidence.
- Dependencies: M2, provider/search credentials and limits, permitted fixtures.
- Tests/evals: extraction cases, evidence/excerpt integrity, unavailable sources, stale material, tool denial, injection and SSRF cases, cost exhaustion and idempotent restart.
- Done when: one candidate's applicable requirements all have findings with preserved provenance or explicit unknown reasons, under the approved execution budget.

## M4 — Verification

- Objective: separate generated claims from verified support.
- Deliverables: deterministic reference/coverage/freshness/arithmetic checks, semantic verification, conflict preservation, bounded re-research, verifier inspection UI.
- Dependencies: M3 and human-labeled verification cases.
- Tests/evals: unsupported and overstated claims, irrelevant excerpts, contradictory sources, missing dates, stale pricing, negative-evidence distinctions; compare semantic results against labels.
- Done when: known unsupported critical fixture claims fail, conflicts retain both sources, re-research obeys the existing cap, and failed checks remain visible in the report.

## M5 — First complete reviewed assessment

- Objective: deliver the full useful path for two candidates.
- Deliverables: comparison matrix, hard-constraint eligibility, transparent preferences, evidence panels, uncertainty/cost scenarios, provisional recommendation, review actions, immutable accepted revision, HTML/JSON export.
- Dependencies: M4 and the selected real pilot.
- Tests/evals: complete browser flow; requirement/candidate coverage; export provenance; unauthorized review denial; revision invalidates acceptance; repeat-N consistency; held-out suite and human review.
- Done when: two scoped candidates can be assessed, every applicable requirement receives one current verdict, all important assertions have sufficient support, unknowns remain visible, the user explicitly accepts a specific report revision, and the approved eval gates pass.

## M6 — Internal MCP evidence interface

- Objective: expose the same governed vendor/evidence services through MCP.
- Deliverables: official-SDK server with the minimum necessary vendor/assessment/requirement/finding/evidence tools; explicit tool permissions; authenticated HTTP deployment if exposed remotely; shared domain services and audit correlation.
- Dependencies: M5 domain behavior; M1/M3 external MCP experience; current spec/security compatibility review.
- Tests/evals: schema validation, wrong-audience/expired token rejection, no upstream token passthrough, project isolation, denied writes, duplicate evidence input, trace redaction. Keep STDIO and HTTP credential models distinct.
- Done when: one external MCP is consumed and the internal MCP works against the same authorized records, with permission and transport-specific authentication tests passing.

## M7 — Model routing comparison and control hardening

- Objective: prove routing choices improve the quality/cost tradeoff without hidden fallback.
- Deliverables: versioned configuration for at least two model classes; evaluated providers as budget permits; routing records before calls; exact price/model versions; retry/fallback taxonomy; evaluation cost dashboard.
- Dependencies: M5 baseline; M0 budget and held-out labels. Minimum routing and caps already exist in M3.
- Tests/evals: deterministic route selection for task/context/capability/budget cases; unavailable provider and invalid output; reservation races; full attempt accounting; matched quality/cost/latency evaluation.
- Done when: two model classes work under explicit policy, each routed call has a prior decision, all fallbacks are recorded and authorized by error class, and the measured comparison justifies configuration. Multiple providers are optional until approved; no silent substitution.

## M8 — Second linked category and existing-stack assessment

- Objective: validate generalization beyond one comparison.
- Deliverables: second category criteria/corpus, dependency links, existing-stack baseline, keep/configure/upgrade/replace/investigate actions, compatibility and migration caveats. If existing-stack review is the chosen pilot, implement its minimum input/action fields earlier in M2/M5 and expand here.
- Dependencies: M5–M7, second-category labels and source policies.
- Tests/evals: original category regression, dependency requirement propagation, incompatible deployment combination, no-evidence migration claim, unknown migration cost, legitimate retain-current-stack case.
- Done when: two linked decisions retain their requirements/evidence and the review identifies cross-choice constraints without inventing internal facts or forcing a replacement.

## M9 — Pilot release and operations

- Objective: operate the complete product for invited users.
- Deliverables: selected hosting/region, TLS and session configuration, managed PostgreSQL backups, private artifact access/retention, deployment/rollback steps, monitoring, quotas, incident guidance, accessible responsive UI, support/feedback path. M8 may follow the first pilot if one-category scope is approved; it is not a hidden blocker on a bounded release.
- Dependencies: M5–M7; infrastructure budget; deployment and data-retention decisions.
- Tests/evals: restore exercise, worker crash/resume, duplicate dispatch, cancellation, authorization and export checks, critical browser flow, keyboard/accessibility checks, trace redaction, held-out regression, controlled live canary, budget limits.
- Done when: an invited user can complete the entire intake-to-accepted-report flow on the deployed environment, agreed reliability/cost/latency gates pass, and rollback plus recovery are demonstrated.

## M10 — Public URL/company/SDK profile discovery (later)

- Objective: reduce intake effort without pretending to know private architecture.
- Deliverables: public-evidence preliminary profile, field-level provenance/uncertainty, user confirmation, safe URL discovery and domain boundaries.
- Dependencies: stable pilot, explicit source and privacy policy, profiling evaluation cases.
- Tests/evals: sparse website, ambiguous company, outdated SDK, unsupported framework detection, blocked domain, redirects/private addresses, source injection.
- Done when: public facts are sourced, inferred details are labeled, private internals remain unknown, and no assessment proceeds on unconfirmed critical assumptions.

## M11 — Authorized integrations and measured validation (later)

- Objective: measure buyer requirements with controlled inputs and experiments.
- Deliverables: separately approved read-only connectors and/or isolated benchmark runner; explicit test protocol, credentials, budgets, dataset provenance, environment metadata, result artifacts.
- Dependencies: product demand, connector-specific authorization/retention design, benchmark permissions, isolated execution design, reproducibility requirements.
- Tests/evals: permission boundaries, test isolation, deterministic calculation, experiment repeatability, cost termination, adversarial artifacts, connector revocation.
- Done when: a buyer can authorize a bounded test, inspect reproducible results and limitations, and distinguish measured evidence from vendor claims. No production mutation or arbitrary SDK execution is enabled by default.

## M12 — Optional specialist-agent experiment

- Objective: test whether specialization earns its complexity.
- Deliverables: baseline versus specialist experiment on identical tools/corpus/models/budget, traces, maintenance assessment, and an adoption/rejection ADR.
- Dependencies: stable single-researcher baseline and a measured bottleneck. This milestone is optional and is not required for a complete product.
- Tests/evals: extraction, faithfulness, coverage, unsupported claims, repeatability, latency, cost, and operational/debugging complexity.
- Done when: predeclared improvement criteria are met without a regression in critical controls, or specialization is explicitly rejected and the single-researcher architecture retained.

## Change history

- 2026-12-04: Changed M1 from an equal-time framework selection contest to LangGraph validation with a small Agno comparison, following the user's direction.
- 2026-12-04: Confirmed LangGraph and removed the Agno comparison and direct LangChain layer from the active plan. M1 now validates the chosen stack integration.


- 2026-12-04: Added confirmed free-credit and CI/CD direction, personal non-commercial demo scope, proposed service choices, and documented hosted-worker limits.
