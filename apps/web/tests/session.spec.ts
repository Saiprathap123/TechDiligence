import { expect, test } from "@playwright/test";

const origin = process.env.BROWSER_TEST_ORIGIN ?? "http://127.0.0.1:3000";

test("private routes reject anonymous requests and cross-origin mutations", async ({ request }) => {
  const response = await request.get("/api/workspace/projects");
  expect(response.status()).toBe(401);
  expect(response.headers()["cache-control"]).toContain("no-store");
  for (const path of ["/auth/sign-in", "/auth/sign-out", "/api/workspace/projects"]) {
    const denied = await request.post(path, {
      headers: { Origin: "https://untrusted.example" }, data: { name: "Unwanted project" },
    });
    expect(denied.status()).toBe(403);
  }
});

test("bridge rejects unsupported routes, pagination and oversized JSON", async ({ request }) => {
  expect((await request.get("/api/workspace/arbitrary-proxy")).status()).toBe(404);
  expect((await request.get("/api/workspace/assessments/not-a-uuid")).status()).toBe(404);
  for (const query of ["limit=101", "offset=10001", "limit=2&limit=3", "url=https://untrusted.example"]) {
    expect((await request.get(`/api/workspace/projects?${query}`)).status()).toBe(400);
  }
  const headers = { Origin: origin };
  expect((await request.post("/api/workspace/projects", { headers, data: "not-json" })).status()).toBe(415);
  expect((await request.post("/api/workspace/projects", {
    headers, data: { name: "x".repeat(512 * 1024) },
  })).status()).toBe(413);
  const anonymous = await request.get("/api/workspace/projects", { headers: { Authorization: "Bearer fabricated" } });
  expect(anonymous.status()).toBe(401);
});

test("OAuth callback cannot authenticate without the initiating browser's verifier", async ({ request }) => {
  const response = await request.get("/auth/callback?code=stolen&next=https://untrusted.example", { maxRedirects: 0 });
  expect(response.status()).toBe(303);
  expect(response.headers().location).toBe(`${origin}/?auth=failed`);
  const session = await request.get("/api/auth/session");
  expect(await session.json()).toMatchObject({ signed_in: false });
});

test("chat bridge enforces its route, body, origin and history boundaries", async ({ request }) => {
  expect((await request.get("/api/chat/conversations")).status()).toBe(401);
  expect((await request.get("/api/chat/arbitrary-proxy")).status()).toBe(404);
  expect((await request.get("/api/chat/conversations?url=https://untrusted.example")).status()).toBe(400);
  expect((await request.post("/api/chat/stream", {
    headers: { Origin: "https://untrusted.example" }, data: { message: "Unwanted call" },
  })).status()).toBe(403);
  expect((await request.post("/api/chat/stream", { headers: { Origin: origin }, data: "not json" })).status()).toBe(415);
  expect((await request.post("/api/chat/stream", { headers: { Origin: origin },
    data: { message: "a".repeat(130 * 1024) },
  })).status()).toBe(413);
  const limit = await request.post("/api/chat/stream", { headers: { Origin: origin }, data: {
    request_id: crypto.randomUUID(), message: "Please continue",
    history: Array.from({ length: 40 }, (_, index) => ({
      role: index % 2 ? "assistant" : "user", content: "Synthetic message",
    })),
  } });
  expect(limit.status()).toBe(422);
  expect((await limit.json()).detail).toContain("last message is still in the input");
});
