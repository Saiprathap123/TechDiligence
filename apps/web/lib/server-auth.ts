import "server-only";
import { createServerClient, parseCookieHeader, serializeCookieHeader } from "@supabase/ssr";

export function appOrigin() {
  const url = new URL(process.env.APP_ORIGIN ?? "http://127.0.0.1:3000");
  if (url.username || url.password || url.search || url.hash || url.pathname !== "/" ||
      (url.protocol !== "https:" && !(url.protocol === "http:" && ["127.0.0.1", "localhost"].includes(url.hostname)))) {
    throw new Error("Invalid application origin");
  }
  return url.origin;
}

export function privateHeaders() {
  return new Headers({ "Cache-Control": "private, no-store", Pragma: "no-cache", Expires: "0" });
}

export function sameOrigin(request: Request) {
  return request.headers.get("origin") === appOrigin();
}

// Per-request server client and cookie adapter, following the official SSR guide:
// https://supabase.com/docs/guides/auth/server-side/creating-a-client
export function authContext(request: Request, headers: Headers) {
  const rawUrl = process.env.SUPABASE_URL;
  const key = process.env.SUPABASE_PUBLISHABLE_KEY;
  if (!rawUrl || !key) return null;
  const url = new URL(rawUrl);
  if (!key.startsWith("sb_publishable_") || url.username || url.password || url.search || url.hash ||
      url.pathname !== "/" || (url.protocol !== "https:" &&
        !(url.protocol === "http:" && ["127.0.0.1", "localhost"].includes(url.hostname)))) {
    throw new Error("Invalid identity configuration");
  }
  const secure = new URL(appOrigin()).protocol === "https:";
  const jar = new Map(parseCookieHeader(request.headers.get("cookie") ?? "").map(c => [c.name, c.value ?? ""]));
  return createServerClient(url.origin, key, {
    cookieOptions: { httpOnly: true, secure, sameSite: "lax", path: "/", maxAge: 60 * 60 * 24 * 7 },
    global: { fetch: (input, init) => fetch(input, {
      ...init, cache: "no-store", signal: AbortSignal.timeout(5000),
    }) },
    cookies: {
      getAll: () => [...jar].map(([name, value]) => ({ name, value })),
      setAll: (updates, cacheHeaders) => {
        for (const { name, value, options } of updates) {
          jar.set(name, value);
          headers.append("Set-Cookie", serializeCookieHeader(name, value, {
            ...options, httpOnly: true, secure, sameSite: "lax", path: "/",
          }));
        }
        for (const [name, value] of Object.entries(cacheHeaders)) headers.set(name, value);
      },
    },
  });
}

export function json(data: object, headers: Headers, status = 200) {
  return Response.json(data, { status, headers });
}

export function homeRedirect(headers: Headers, failed = false) {
  headers.set("Location", `${appOrigin()}/${failed ? "?auth=failed" : ""}`);
  return new Response(null, { status: 303, headers });
}
