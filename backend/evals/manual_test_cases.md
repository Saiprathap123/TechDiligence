# Manual test cases

Paste these into the chat at http://127.0.0.1:3000 exactly as written, typos and all. They're
meant to sound like a real person typing, not like a spec. After the agent shows its
understanding, reply with something short like "yeah that looks right, go ahead" (or correct
it first, which is a good test too).

Each case has a few things worth checking afterwards. None of them is an expected answer;
the point is to see whether the report is honest and useful.

---

## 1. Ticket booking agent, no vendors named

> ok so i'm building a ticket booking agent. basically a few llm agents that search events,
> check if seats are available and then actually book through a payment api. i need to see
> whats going on inside it when something breaks, like which agent called which tool and why a
> booking failed. we're a team of 5, doing around 5k bookings a day, probably 10ish traces per
> booking. i dont want to spend more than 150 a month on this. would be nice to self host
> because theres customer data in there but not a dealbreaker. no idea about data residency
> yet

Check:
- Does the brief keep "self host" as a preference and the $150 as a limit?
- Does it pick sensible platform-level candidates (not just an instrumentation library)?
- Is the budget row `unknown` instead of a made-up yes/no? (Cost at 5k/day isn't computed yet.)
- The text has line breaks in odd places on purpose; nothing should break.

## 2. Vector database, three named

> need to pick a vector db for a RAG thing. qdrant vs pinecone vs weaviate. we have maybe 10
> million chunks, python backend, and we really need metadata filtering and hybrid search
> (keyword + vector). managed would be easier for us since nobody here wants to run infra but
> if self hosting is way cheaper then fine. budget is like 300 a month max. not sure what
> latency we need, depends on the UI honestly

Check:
- All three candidates get researched, with an evidence excerpt behind each `met`.
- "latency" stays `unknown` rather than being guessed.
- Where the sources disagree or say nothing, you see `unknown` or `conflicting`, not a confident verdict.

## 3. Where to host, nothing named

> where should i host the backend for my ai agent app? its a fastapi service, it calls claude
> and a couple of other apis, some requests run for like 2-3 minutes so serverless timeouts
> scare me. i also need a postgres db. just me and one other dev right now, so i dont want
> kubernetes or anything heavy. would like to deploy straight from github. under 50 bucks a
> month for now

Check:
- Candidates are hosting platforms comparable to each other, not a mix of unrelated layers.
- The long-running request point ("2-3 minutes") becomes a real requirement, and each platform
  is judged against it from its own docs.
- The "$50" line stays honest: `unknown` unless a source supports it for this workload.

## 4. Auth provider, a bit of a mess

> thinking about auth for our small saas. clerk, auth0 or supabase auth, not sure which. we
> need google login and email/password, maybe SSO for enterprise customers later (not now).
> prices matter a lot because we're pre revenue, we have maybe 2000 users. i'd prefer
> something that doesnt lock us in too hard but honestly shipping fast matters more. also
> our frontend is next.js

Check:
- "SSO later" is not turned into a hard requirement.
- "Lock-in" is handled as a preference or unknown, not invented facts.
- Next.js support is checked against each vendor's own documentation.

---

## After the report appears

- Open "Verification and evidence" on a few cells. The excerpt should actually say what the
  claim says.
- Look at the run issues list at the bottom. Failed or skipped pages should name the URL and
  the reason.
- Try a correction in chat ("actually make the budget 400") and confirm it asks you to
  approve the new version before researching again.
