import { authContext, json, privateHeaders, sameOrigin } from "../../../lib/server-auth";

export async function POST(request: Request) {
  const headers = privateHeaders();
  try {
    if (!sameOrigin(request)) return json({ detail: "Origin rejected" }, headers, 403);
    const client = authContext(request, headers);
    if (!client) return json({ detail: "Sign-in is not configured" }, headers, 503);
    const { error } = await client.auth.signOut({ scope: "local" });
    return json({ signed_out: !error }, headers, error ? 503 : 200);
  } catch {
    return json({ detail: "Sign-out is unavailable" }, headers, 503);
  }
}
