import { authContext, json, privateHeaders, sameOrigin } from "../../../../lib/server-auth";

export const runtime = "nodejs";
const uuid = /^[0-9a-f-]{36}$/i;

async function handle(request: Request, context: { params: Promise<{ path: string[] }> }) {
  const headers = privateHeaders();
  try {
    const path = (await context.params).path;
    const stream = request.method === "POST" && path.join("/") === "stream";
    const list = request.method === "GET" && path.join("/") === "conversations";
    const detail = request.method === "GET" && path.length === 2 && path[0] === "conversations" && uuid.test(path[1]);
    const resume = request.method === "POST" && path.length === 3 && path[0] === "conversations" &&
      uuid.test(path[1]) && path[2] === "resume";
    const answer = request.method === "POST" && path.length === 3 && path[0] === "conversations" &&
      uuid.test(path[1]) && path[2] === "answer";
    if (!stream && !list && !detail && !resume && !answer) return json({ detail: "Not found" }, headers, 404);
    const streaming = stream || resume || answer;
    if (streaming && !sameOrigin(request)) return json({ detail: "Origin rejected" }, headers, 403);
    const query = new URL(request.url).searchParams;
    for (const [key, value] of query) {
      if (!list || !["limit", "offset"].includes(key) || query.getAll(key).length !== 1 ||
          !/^\d{1,5}$/.test(value) || (key === "limit" ? +value < 1 || +value > 100 : +value > 10000)) {
        return json({ detail: "Invalid pagination" }, headers, 400);
      }
    }
    let body: string | undefined;
    if (streaming) {
      if (request.headers.get("content-type")?.split(";")[0].trim() !== "application/json") {
        return json({ detail: "JSON required" }, headers, 415);
      }
      const reader = request.body?.getReader();
      const chunks: Uint8Array[] = [];
      let size = 0;
      if (reader) {
        while (true) {
          const part = await reader.read();
          if (part.done) break;
          size += part.value.byteLength;
          if (size > 4 * 1024 * 1024) {
            await reader.cancel();
            return json({ detail: "Request too large" }, headers, 413);
          }
          chunks.push(part.value);
        }
      }
      body = Buffer.concat(chunks).toString("utf8");
      try { JSON.parse(body); } catch { return json({ detail: "Invalid JSON" }, headers, 400); }
    }
    const upstreamHeaders = new Headers({ "Content-Type": "application/json" });
    const client = authContext(request, headers);
    if (client) {
      const { data, error } = await client.auth.getUser();
      if (error && error.name !== "AuthSessionMissingError") {
        return json({ detail: "Please sign in again or sign out to continue as a guest" }, headers,
          error.status && error.status >= 500 ? 503 : 401);
      }
      if (data.user) {
        const session = (await client.auth.getSession()).data.session;
        if (!session) return json({ detail: "Please sign in again" }, headers, 401);
        upstreamHeaders.set("Authorization", `Bearer ${session.access_token}`);
      }
    }
    if (!stream && !upstreamHeaders.has("Authorization")) {  // everything but a guest chat needs sign-in
      return json({ detail: "Sign in to access conversation history" }, headers, 401);
    }
    const target = new URL(`/api/v1/chat/${path.join("/")}`, process.env.INTERNAL_API_ORIGIN ?? "http://127.0.0.1:8000");
    target.search = query.toString();
    const upstream = await fetch(target, {
      method: request.method, headers: upstreamHeaders, body, cache: "no-store", redirect: "error",
      signal: AbortSignal.any([request.signal, AbortSignal.timeout(3_650_000)]),
    });
    if (!upstream.ok) {
      const status = [401, 404, 409, 422, 429].includes(upstream.status) ? upstream.status : 503;
      const failure = await upstream.json().catch(() => ({}));
      const conversationLimit = failure.detail?.code === "conversation_limit";
      const message = failure.detail?.code === "invalid_chat_state" ? "This temporary conversation state expired or changed. Your last message is still in the input. Start a new chat to continue." :
        conversationLimit ? "This conversation reached its message or context limit. Your last message is still in the input. Start a new chat to continue." :
        status === 429 ? "Chat is busy. Please try again shortly." :
        failure.detail?.code === "nothing_to_resume" ? "There is no interrupted response to resume." :
        failure.detail?.code === "nothing_to_answer" ? "No question is waiting for an answer any more." :
        status === 409 ? "This turn is already running or was interrupted. Start a new turn." :
        status === 422 && answer ? "Those answers do not match the question. Reload the conversation and try again." :
        status === 422 ? "The message or conversation exceeds the supported limits. Your last message is still in the input. Shorten it or start a new chat." :
        status === 401 ? "Your account could not be verified. Please sign in again." : "Chat is unavailable. Please try later.";
      return json({ detail: message }, headers, status);
    }
    if (!streaming) return json(await upstream.json(), headers);
    headers.set("Content-Type", "text/event-stream; charset=utf-8");
    headers.set("X-Accel-Buffering", "no");
    return new Response(upstream.body, { headers });
  } catch {
    return json({ detail: "Chat is unavailable. Please try later." }, headers, 503);
  }
}

export const GET = handle;
export const POST = handle;
