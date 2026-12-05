import { appOrigin, authContext, json, privateHeaders, sameOrigin } from "../../../lib/server-auth";

export async function POST(request: Request) {
  const headers = privateHeaders();
  try {
    if (!sameOrigin(request)) return json({ detail: "Origin rejected" }, headers, 403);
    const client = authContext(request, headers);
    if (!client) return json({ detail: "Sign-in is not configured" }, headers, 503);
    const { data, error } = await client.auth.signInWithOAuth({
      provider: "github", options: { redirectTo: `${appOrigin()}/auth/callback`, skipBrowserRedirect: true },
    });
    if (error || !data.url) return json({ detail: "Sign-in is unavailable" }, headers, 503);
    // The browser navigates only after this same-origin POST stores the PKCE cookie.
    return json({ url: data.url }, headers);
  } catch {
    return json({ detail: "Sign-in is unavailable" }, headers, 503);
  }
}
