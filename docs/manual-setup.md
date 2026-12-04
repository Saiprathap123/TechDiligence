# Hands-on setup: personal development project

The first task is creating your personal Supabase Free project. No paid upgrade is required for these configuration steps; remain within the provider's free limits. Browser sign-in and the save-draft UI are not implemented yet, so provider configuration alone will not add a working login button.

## 1. Create the Supabase project

Create a project named TechDiligence in a nearby region, with a unique database password saved privately. Keep the plan Free. The Project URL is public configuration and can be shared in chat; passwords, connection strings, service-role/secret keys, access tokens, and OAuth client secrets must stay out of chat, screenshots, and Git.

The supplied Project URL has been used only to set `AUTH_ISSUER` in ignored local `.env` and inspect public signing-key metadata. No hosted migration, database connection, or account change was performed by the agent.

## 2. Configure GitHub as a sign-in provider

In Supabase Authentication, open Sign In / Providers and the GitHub panel. Copy its OAuth callback URL. Create a personal [GitHub OAuth App](https://github.com/settings/applications/new) named TechDiligence Local, with homepage `http://127.0.0.1:3000` and that Supabase callback URL. Paste the generated Client ID and Client Secret directly into Supabase, enable GitHub, and save. Leave sign-in without an email disabled for this pilot.

The provider callback is `https://<project-ref>.supabase.co/auth/v1/callback`; it is different from the future app callback. Once the browser sign-in slice is ready, set the Supabase Site URL to `http://127.0.0.1:3000` and allow the app redirect `http://127.0.0.1:3000/auth/callback`. Do not test that app route before it exists. [Official guide](https://supabase.com/docs/guides/auth/social-sign-in/auth-github)

## 3. Check signing-key compatibility

The backend supports ES256 and RS256 public-key verification, with issuer `<project-url>/auth/v1` and audience `authenticated`. It does not accept a legacy HS256 shared signing secret. The supplied project's public JWKS advertised ES256 when checked. Key setup or rotation on an existing project needs deliberate review; no secret key is needed by the backend verifier. [Signing-key guide](https://supabase.com/docs/guides/auth/signing-keys)

## 4. Database connection: a separate later setup

Do not assume the Project URL connects PostgreSQL. For a native backend connection, obtain the direct or session-pooler URI from Supabase's Connect dialog and store it only in private root `.env` as `DATABASE_URL`. Use the session pooler if your network is IPv4-only. Include the provider's TLS settings and percent-encode reserved characters in the password. Do not switch to transaction pooling for migrations without a compatibility check. [Connection guide](https://supabase.com/docs/guides/database/connecting-to-postgres)

Do not run the integration tests against the hosted project. They belong in a disposable database. Hosted migrations are not part of this hands-on task yet. Local Compose can provide PostgreSQL while Supabase provides identity, so creating a hosted project does not require moving local data immediately.

## 5. Local configuration and useful checks

Preserve an existing `.env`; copy `.env.example` only if it is absent. Compose needs a unique URL-safe `POSTGRES_PASSWORD`, and supplies the container database URL itself. Native processes use environment variables or uv's `--env-file` flag; `.env` is not automatically imported by plain Python.

From `backend/`, after configuring only the services you intend to use:

```powershell
uv run --env-file ../.env alembic upgrade head
uv run --env-file ../.env uvicorn vendor_intelligence.api:app --host 127.0.0.1 --port 8000
```

The migration command writes to the `DATABASE_URL` you selected. Run it only when you are ready to initialize that development database. No downgrade or destructive reset is needed for normal setup.

With no login token, `POST /api/v1/projects` should return 401. That is an expected access check. Browser login and authorized save/reload will be tested after the UI slice is implemented. Never paste a token into chat to troubleshoot it.
