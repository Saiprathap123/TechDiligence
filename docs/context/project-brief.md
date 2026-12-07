# Project brief: AI Technical Vendor Intelligence

Date: 2026-12-04
Status: proposed; based on the current user brief and discussion, excluding vision.md.

Current interaction direction (2026-12-05): [chat-first agentic platform](../chat-first-platform-plan.md). Sign-in is optional; guests use temporary sessions, and only signed-in users receive automatic stored history/activity. No mandatory project creation, manual save, or separate scope form. Groq free quota is the first model-provider direction; additional providers can follow. The existing prototype does not yet implement this conversation/runtime design.

## Problem

Technology decisions require combining scattered documentation, pricing, security statements, project activity, and operational evidence. Generic comparisons omit the buyer's constraints, obscure uncertainty, and rarely preserve enough provenance to review a conclusion. Existing-stack teams also need to know whether a problem warrants configuration changes, upgrades, or replacement.

## Target users

Engineering leads, architects, AI engineers, and technical founders/studios planning a new application, comparing named technologies, or reviewing an existing stack. The initial target user and real pilot remain unselected.

## Product goal

Produce a reviewable technical decision record: requirements, scoped candidates, evidence, verdicts, tradeoffs, unresolved questions, verification, and human acceptance. Broader application context contains linked decisions, each comparing 2–5 candidates. Prefer unknown over unsupported certainty.

## Scope

Three entry points share one assessment engine: new application planning, explicit comparisons, and existing-stack review. Cover frontend, backend, data, AI/model providers and deployments, agents/workflows, infrastructure, supporting services, and operations through an expandable taxonomy. Roll out validated criteria category by category.

First release: a bounded selected decision with public research, user-confirmed requirements, technical/pricing/security/deployment/integration/project-health findings, evidence freshness, verification, weighted preferences, hard constraints, review, reporting, persistence, authentication, budgets, routing, MCP, observability, and evals.

Existing-stack actions may be keep/configure/upgrade/replace/investigate. Evidence of a gap and migration constraints are required for replacement advice. URL/company/SDK discovery produces only a preliminary profile and is staged after the initial release. Buyer-defined execution tests and private integrations come later.

## Non-goals

Business-demand validation, procurement/contracts/legal review, automated purchase or migration, security certification, full third-party risk management, autonomous approval, unsupported universal scores, initial Drive/Slack access, enterprise billing, and complex tenant administration.

## Differentiation hypothesis

Combine requirement-level evidence and explicit unknowns with stack dependencies, an existing-stack baseline, reproducible evaluations, and review history. Later connect documentary research to measured buyer tests. This is intended differentiation, not a verified claim that competitors lack these capabilities. The [reference register](../plan-of-action.md#12-reference-repository-register) records known overlaps and research limitations.

## Reliability requirements

Use four verdicts: met/unmet/unknown/conflicting. Community sources alone cannot establish security, compliance, pricing, contractual, or official-feature facts. Preserve contradictory evidence. Derive confidence from source suitability, verification, and age. Missing evidence never proves absence. All fetched content is untrusted data. Never use employer code, documents, data, or prompts.

## Assumptions

- Browser-based product with an invite-only pilot and simple ownership, subject to approval.
- One validated category and two candidates first; broader category coverage follows evaluation.
- Users confirm inferred requirements and stack information.
- Documentation can establish documented capabilities, not production outcomes.
- A lead agent, parallel per-vendor research workers sharing one definition, and an independent verifier are approved. LangGraph, Langfuse, PostgreSQL, FastAPI, and Next.js are user-confirmed. No Agno comparison or direct LangChain application layer is planned. Validate the chosen stack integration; model/provider selection remains open.

## Open decisions

Pilot scenario/category/vendors; model providers and exact models; monthly and assessment budgets; deployment/region/identity; queue and storage services; external MCP and search provider; dataset permissions, labels, thresholds, and freshness windows. None is implicitly accepted by this brief.

Budget direction is confirmed: official free quotas/legitimate credits first, default zero new cash spending, no automatic paid fallback. Exact execution limits remain open. CI/CD is required. The hosted version is a personal, non-commercial demo. Supabase Auth/PostgreSQL/storage, Vercel Hobby frontend, and Langfuse Cloud Hobby are proposed services; an always-on free worker remains unverified. See the [free-tier and CI/CD plan](../free-tier-and-ci-cd-plan.md).

## Success

A real user can inspect every applicable requirement/candidate result, follow its evidence or understand why it is unknown, review the limits and costs, and explicitly accept a versioned recommendation. Release gates and validation sequence are in [milestones](../milestones.md); architecture and next decisions are in [the plan](../plan-of-action.md).

## Change history

- 2026-12-04: Recorded the user's LangGraph-primary direction; retained validation and optional LangChain integrations.


- 2026-12-04: Recorded the confirmed core stack and removed the Agno comparison and direct LangChain layer from the active plan.

- 2026-12-04: Added confirmed free-credit and CI/CD direction, personal non-commercial demo scope, proposed service choices, and documented hosted-worker limits.
