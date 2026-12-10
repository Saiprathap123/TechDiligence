# Hands-on setup: personal development project

Use your personal Supabase Free project for GitHub sign-in. No paid upgrade is required for these configuration steps; remain within the provider's free limits. PostgreSQL can stay local while Supabase supplies identity.

## 1. Create the Supabase project

Create a project named TechDiligence in a nearby region, with a unique database password saved privately. Keep the plan Free. The Project URL is public configuration and can be shared in chat; passwords, connection strings, service-role/secret keys, access tokens, and OAuth client secrets must stay out of chat, screenshots, and Git.

The supplied Project URL has been used only to set `AUTH_ISSUER` in ignored local `.env` and inspect public signing-key metadata. No hosted migration, database connection, or account change was performed by the agent.

## 2. Configure GitHub as a sign-in provider

In Supabase Authentication, open Sign In / Providers and the GitHub panel. Copy its OAuth callback URL. Create a personal [GitHub OAuth App](https://github.com/settings/applications/new) named TechDiligence Local, with homepage `http://127.0.0.1:3000` and that Supabase callback URL. Paste the generated Client ID and Client Secret directly into Supabase, enable GitHub, and save. Leave sign-in without an email disabled for this pilot.

The provider callback is `https://<project-ref>.supabase.co/auth/v1/callback`; it is different from the app callback. Set the Supabase Site URL to `http://127.0.0.1:3000` and allow the exact app redirect `http://127.0.0.1:3000/auth/callback`. Use `127.0.0.1` consistently rather than mixing it with `localhost`. [Official guide](https://supabase.com/docs/guides/auth/social-sign-in/auth-github)

## 3. Check signing-key compatibility

The backend supports ES256 and RS256 public-key verification, with issuer `<project-url>/auth/v1` and audience `authenticated`. It does not accept a legacy HS256 shared signing secret. The supplied project's public JWKS advertised ES256 when checked. Key setup or rotation on an existing project needs deliberate review; no secret key is needed by the backend verifier. [Signing-key guide](https://supabase.com/docs/guides/auth/signing-keys)

## 4. Database connection: a separate later setup

Do not assume the Project URL connects PostgreSQL. For a native backend connection, obtain the direct or session-pooler URI from Supabase's Connect dialog and store it only in private root `.env` as `DATABASE_URL`. Use the session pooler if your network is IPv4-only. Include the provider's TLS settings and percent-encode reserved characters in the password. Do not switch to transaction pooling for migrations without a compatibility check. [Connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres)

Do not run the integration tests against the hosted project. They belong in a disposable database. Hosted migrations are not part of this hands-on task yet. Local Compose can provide PostgreSQL while Supabase provides identity, so creating a hosted project does not require moving local data immediately.

## 5. Local configuration and useful checks

Preserve an existing `.env`; copy `.env.example` only if it is absent. Compose needs a unique URL-safe `POSTGRES_PASSWORD`, and supplies the container database URL itself. Native processes use environment variables or uv's `--env-file` flag; `.env` is not automatically imported by plain Python.

For native Next.js, copy `apps/web/.env.example` to `apps/web/.env.local` only if absent, then set `SUPABASE_URL` to your Project URL and `SUPABASE_PUBLISHABLE_KEY` to its **publishable** key (`sb_publishable_...`) from Supabase's API Keys settings. Set `APP_ORIGIN=http://127.0.0.1:3000`. Restart Next.js after configuration changes. For Compose, place those three settings in the root `.env` instead. Do not use a service-role key, secret key, OAuth client secret, or legacy shared JWT secret. All these Next.js settings stay server-side; no `NEXT_PUBLIC` key is required.

The backend `AUTH_ISSUER` must be the same project's URL plus `/auth/v1`. Its `DATABASE_URL` must refer to an initialized development database (local PostgreSQL is sufficient). Provider configuration alone does not initialize a database. If browser settings are absent, guest chat is available when Groq is configured, and sign-in is unavailable.

From `backend/`, after configuring only the services you intend to use:

```powershell
uv run --env-file ../.env alembic upgrade head
uv run --env-file ../.env uvicorn vendor_intelligence.api.main:app --host 127.0.0.1 --port 8000
# On Windows also add: --loop vendor_intelligence.api.loop:new_loop  (graph checkpoints need it)
```

The migration command writes to the `DATABASE_URL` you selected. Run it only when you are ready to initialize that development database. No downgrade or destructive reset is needed for normal setup.

With no login token, `GET /api/v1/chat/conversations` returns 401. In the UI, sign in with GitHub and send a message. History and activity are saved automatically. Reload and open the conversation from Recent conversations; verify sign-out hides it. No project creation, scope form or manual save is required. Old project/draft and scope-preview endpoints return 404. Never paste tokens into chat to troubleshoot sign-in.

Failed writes are not automatically retried: reload projects/drafts before deciding to save again. Drafts are immutable snapshots and open read-only; changing the form does not change an existing saved draft. Actual GitHub OAuth needs this private manual setup; CI uses synthetic Auth and disposable PostgreSQL instead.
