import { authContext, json, privateHeaders } from "../../../../lib/server-auth";

export async function GET(request: Request) {
  const headers = privateHeaders();
  try {
    const client = authContext(request, headers);
    if (!client) return json({ available: false, signed_in: false }, headers);
    const { data, error } = await client.auth.getUser();
    if (error && error.status && error.status >= 500) {
      return json({ detail: "Sign-in is unavailable" }, headers, 503);
    }
    return json({ available: true, signed_in: Boolean(data.user && !error), email: data.user?.email ?? null }, headers);
  } catch {
    return json({ detail: "Sign-in is unavailable" }, headers, 503);
  }
}
