import { authContext, json, privateHeaders, sameOrigin } from "../../../../lib/server-auth";

const uuid = "[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}";
const projectDrafts = new RegExp(`^projects/${uuid}/assessments$`);
const draft = new RegExp(`^assessments/${uuid}$`);
const maxBody = 512 * 1024;

async function handle(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const headers = privateHeaders();
  try {
    if (request.method === "POST" && !sameOrigin(request)) return json({ detail: "Origin rejected" }, headers, 403);
    const { path } = await context.params;
    const route = path.join("/");
    const list = route === "projects" || projectDrafts.test(route);
    if (!list && !(request.method === "GET" && draft.test(route))) {
      return json({ detail: "Not found" }, headers, 404);
    }
    const query = new URL(request.url).searchParams;
    for (const [key, value] of query) {
      if (!list || request.method !== "GET" || !["limit", "offset"].includes(key) ||
          query.getAll(key).length !== 1 || !/^\d{1,5}$/.test(value) ||
          (key === "limit" ? Number(value) < 1 || Number(value) > 100 : Number(value) > 10000)) {
        return json({ detail: "Invalid pagination" }, headers, 400);
      }
    }
    let body: string | undefined;
    if (request.method === "POST") {
      if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") {
        return json({ detail: "JSON required" }, headers, 415);
      }
      const reader = request.body?.getReader();
      const chunks: Uint8Array[] = [];
      let size = 0;
      if (reader) {
        while (true) {
          const next = await reader.read();
          if (next.done) break;
          size += next.value.length;
          if (size > maxBody) {
            await reader.cancel();
            return json({ detail: "Request too large" }, headers, 413);
          }
          chunks.push(next.value);
        }
      }
      body = Buffer.concat(chunks).toString("utf8");
      try { JSON.parse(body); } catch { return json({ detail: "Invalid JSON" }, headers, 400); }
    }
    const client = authContext(request, headers);
    if (!client) return json({ detail: "Sign-in is not configured" }, headers, 503);
    const { data: identity, error } = await client.auth.getUser();
    if (error || !identity.user) return json({ detail: "Sign in again to continue" }, headers, 401);
    const { data } = await client.auth.getSession();
    if (!data.session) return json({ detail: "Sign in again to continue" }, headers, 401);
    const origin = process.env.INTERNAL_API_ORIGIN ?? "http://127.0.0.1:8000";
    const target = new URL(`/api/v1/${route}`, origin);
    target.search = query.toString();
    const upstream = await fetch(target, {
      method: request.method, cache: "no-store", redirect: "error", signal: AbortSignal.timeout(15000),
      headers: { Authorization: `Bearer ${data.session.access_token}`, "Content-Type": "application/json" }, body,
    });
    if (!upstream.ok) return json({ detail: "Workspace request failed" }, headers,
      [401, 404, 422].includes(upstream.status) ? upstream.status : 503);
    return json(await upstream.json(), headers, upstream.status);
  } catch {
    return json({ detail: "Workspace is unavailable" }, headers, 503);
  }
}

export const GET = handle;
export const POST = handle;
