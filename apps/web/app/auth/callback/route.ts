import { authContext, homeRedirect, privateHeaders } from "../../../lib/server-auth";

export async function GET(request: Request) {
  const headers = privateHeaders();
  try {
    const code = new URL(request.url).searchParams.get("code");
    const client = authContext(request, headers);
    if (!code || code.length > 4096 || !client) return homeRedirect(headers, true);
    const { error } = await client.auth.exchangeCodeForSession(code);
    return homeRedirect(headers, Boolean(error));
  } catch {
    return homeRedirect(headers, true);
  }
}
