# Browser sign-in and saved drafts

Historical implementation record: the project/draft and scope-preview APIs below are retired. See [the living plan](plan-of-action.md) for current chat behavior and the cleanup/research sequence.

Scope: GitHub sign-in through Supabase Auth, a project list/create form, and saving/listing/reloading immutable assessment drafts. Anonymous scope validation remains available. Saving never starts research or model calls. No hosted deployment or database migration is part of this slice.

## Contracts and boundaries

- The browser uses same-origin Next.js route handlers. Supabase's official SSR SDK performs PKCE code exchange and refresh using HttpOnly, SameSite=Lax cookies (Secure on HTTPS). No browser Supabase client or localStorage tokens. This server-only session design deliberately differs from Supabase's shared browser/server client example.
- Sign-in and sign-out require POST with the configured `APP_ORIGIN`. Callback destinations are fixed; incoming host/forwarded-host and `next` parameters cannot choose a redirect. PKCE binds the callback to the initiating browser.
- Session responses expose only signed-in state and a display email. Server-side `getUser()` confirms the session with Auth before a token is forwarded; FastAPI independently verifies its signature, issuer, audience, expiry, role, and subject and enforces ownership.
- The workspace bridge allows only existing project/draft routes and bounded pagination. It forwards the user's bearer token, never browser cookies, provider tokens, user-supplied authorization, or a service key. Mutations require the configured origin and JSON, with a 512 KiB body limit. Requests have timeouts and no application retries. Ambiguous writes direct the user to reload lists before deciding to retry.
- Authentication, cookies, and private data responses use `private, no-store`; redirects and errors must preserve refreshed/cleared cookies. No session singleton shared between requests. Production rate limiting and deployment hardening remain release gates.

## User flow

Sign in → select/create a project → fill or validate scope → save a new draft → reload saved drafts → open a draft's read-only detail. Existing drafts are immutable; opening one must not silently flatten or drop requirement IDs/weights/context when copying into the simplified intake form. Sign-out removes private workspace state. Failed writes never show a success message or retry automatically.

Users may also fill the scope before signing in. Immediately before leaving for OAuth, the app stores only the raw scope fields in this tab's `sessionStorage`, with a 30-minute recovery window. On return (including cancelled sign-in), the app consumes/removes that entry, validates its version/type/size/age, restores exact partial text, and marks it unsaved. An empty or invalid form does not block sign-in; unavailable storage blocks navigation when there are inputs to protect. Auth tokens never enter this storage. This is temporary navigation recovery, not autosave or a substitute for PostgreSQL drafts. Closing the tab clears its session storage; expired entries are discarded when read.

## Acceptance and verification

1. Anonymous scope validation still passes existing browser tests; protected bridge routes reject anonymous requests.
2. Cross-origin writes, unsupported paths, malformed IDs/query inputs, and oversized bodies are rejected without forwarding.
3. Sign-in sends a PKCE verifier cookie; callback without its verifier or with an invalid code cannot authenticate. Redirects stay at the configured origin.
4. A local synthetic Auth fixture exercises the real SDK/Next.js route handlers and signed JWT verification. Saved drafts pass through real FastAPI and disposable PostgreSQL, survive reload, and stay isolated between users. Fixture auth code never enters production application code.
5. Browser tests cover save/list/read, sign-out, failure feedback, and responsive layout. No live GitHub/Supabase credentials are needed in CI. Actual hosted GitHub login remains a manual check using private user configuration.

## Sources checked

- [Supabase SSR client](https://supabase.com/docs/guides/auth/server-side/creating-a-client): per-request clients, cookie adapters, verified identity, and cache handling.
- [Supabase GitHub OAuth](https://supabase.com/docs/guides/auth/social-sign-in/auth-github): server PKCE start/callback and provider configuration.
- [Supabase advanced SSR guide](https://supabase.com/docs/guides/auth/server-side/advanced-guide): refresh, cookie propagation, and local sign-out scope.
- Installed Next.js docs: `app/getting-started/route-handlers.md` and `app/api-reference/functions/cookies.md` for request handlers and response cookie writes.
- [HTML Web Storage specification](https://html.spec.whatwg.org/multipage/webstorage.html#the-sessionstorage-attribute): navigation recovery uses the window's session storage and handles unavailable storage.
