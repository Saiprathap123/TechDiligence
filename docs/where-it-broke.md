# Where it broke and how I fixed it

Five things that went wrong while building TechDiligence, a handful of smaller ones, what caused
each, and what stops it from happening again. One was found by CI, one by my own tests, and three
in live runs against real vendor documentation and a real model. Each fix has a regression test
unless noted.

## 1. Every candidate came back "research incomplete" (found by CI)

**What I saw.** On the first run in CI, signed-in research failed for every candidate and the
report said "research incomplete". The offline tests had passed.

**Cause.** The researcher loop is a LangGraph subgraph compiled without a checkpointer, because it
can run 80 steps and saving each one would store a lot of fetched page text. The API runs the
parent graph with `durability="sync"`. In LangGraph 1.2.25 the stateless subgraph inherits "sync",
waits for a checkpoint write it never makes, and raises
`AttributeError: ... '_put_checkpoint_fut'`. My own error handler caught it, kept the partial
results, and reported "research incomplete". That is what the handler is for, and here it hid a real
bug.

**Fix.** The researcher loop now runs with `durability="async"` set explicitly, with a comment
saying why. The new test runs the whole chat graph with `durability="sync"`, the way the API does.

**What I took from it.** A handler that keeps partial results will also keep a bug looking like a
partial result. Tests have to use the production durability mode, and a failure that every
candidate shares is a defect, not a data problem.

## 2. A follow-up would have replaced a full result with a fragment (found by my own test)

**What I saw.** When a researcher asks the user a question, the run pauses (`interrupt()`) and the
answer arrives later as a new request. I first proved with an offline spike that an interrupt
raised inside the nested research graph pauses the whole thread and resumes without repeating
finished steps. Only the interrupted node re-runs from its top. Then my flow test showed the
follow-up researcher starting from nothing.

**Cause.** Each request builds its own run context, so the researchers' working notes (pages read,
findings recorded) were gone when the answer arrived. A focused follow-up would have returned a
fragment, and the graph replaces a candidate's result with the newest one, so a partial answer
could have overwritten a full one.

**Fix.** The notes are held in the process for an hour while the run waits (`graph/paused.py`),
so the follow-up re-checks only the asked requirements. If the notes are gone (a restart, or a long
wait) the candidate is researched again from the start, which is slower but never wrong. The saved
graph state deliberately holds no page text.

**Test.** `test_after_a_restart_the_asked_candidate_is_researched_again_not_replaced_by_a_fragment`
clears the held notes and checks the candidate keeps all of its findings.

## 3. A plan marked "within budget" that the buyer's volume had outgrown (live run)

**What I saw.** On a five-vendor brief with 50,000 monthly users and a $1,500 cap, the report said
Auth0's Free plan was "$0.00 per month, within the cap". The cost table next to it listed the same
plan as over its limit at that volume.

**Cause.** The calculator reported a $0 total and a status of "over plan limit", then judged "fits
the budget" from the total alone. A plan that cannot serve the volume at any price counted as the
cheapest fit.

**Fix.** A plan the volume outgrows never fits a budget. The "unmet" wording now separates plans
that cost too much from plans that cannot serve the volume, so it can no longer say a plan "is at
least $0.00".

**Test.** `test_a_free_plan_the_volume_outgrows_never_satisfies_the_budget`.

## 4. "SAML SSO with SCIM" came back unknown for WorkOS, whose product is SSO (live run)

**What I saw.** One requirement, two capabilities. The verifier rejected the finding because the
cited excerpts defined SCIM but did not confirm it, so WorkOS showed "unknown" for the combined requirement.

**Cause.** The verifier was right. The requirement joined two facts, and one missing half failed
the whole cell.

**Fix.** The understanding step now writes one brief item per capability. I added three live
cases to the understanding eval (joined capabilities, a deadline that must not become a hard
constraint, named vendors kept as written). On the re-run WorkOS showed SSO and SCIM separately,
both met.

## 5. A search rate limit left a vendor with no evidence (live run)

**What I saw.** On the second run, Clerk was unknown on every requirement. The report said the
search service's free rate limit had been reached, and it guessed nothing.

**Cause.** Five candidates search in parallel against a keyless service.

**Fix.** Failing safe was right, but a limit that clears in seconds should not cost a vendor.
Searches now retry with a growing pause (3 seconds, doubling, four tries) and only for a rate
limit; any other failure is reported at once. The retry is tested. I have not measured it on a
live run since.

## Smaller ones

- **Vendor names dropped.** "Clerk, Auth0 or Supabase Auth" never reached the plan, because the
  brief had no field for names, and the lead chose its own vendors. The brief now carries the
  names, checked against the user's own words, and code adds back any named vendor the lead left
  out.
- **A vendor's own docs excluded.** Auth0's company was set to Okta, so only `okta.com` was
  trusted and Auth0's documentation was out of bounds. The product and its parent company are each
  verified, and every domain that passes is trusted.
- **Price research skipped.** Cost was only computed when the buyer gave a hard monthly cap, so
  "prices matter a lot" produced no cost comparison. Price is now always researched and computed.
- **Doubled model cost in traces.** The model SDK opens its own span for each request, which showed
  as a second model call with its tokens and cost counted again. Only our own observations are
  exported now.
- **Migration refused to run.** The checkpointer library's setup uses `CREATE INDEX CONCURRENTLY`,
  which Postgres refuses inside Alembic's transaction. The migration applies the library's
  statements without it, on tables that are new and empty, and a test fails if the library adds
  one.
- **Windows.** The async Postgres driver cannot use the default Proactor event loop, so the API
  starts with a selector loop.

## Next

The write path. TechDiligence only reads, so it does not yet show an action that changes another
system surviving a crash exactly once. The design is an approval of the exact payload, a journal
written before and after the call, a read-back check, and no replay of an outcome that cannot be
confirmed.
