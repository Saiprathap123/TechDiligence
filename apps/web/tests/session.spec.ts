import { expect, test } from "@playwright/test";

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

test("OAuth callback cannot authenticate without the initiating browser's verifier", async ({ request }) => {
  const response = await request.get("/auth/callback?code=stolen&next=https://untrusted.example", { maxRedirects: 0 });
  expect(response.status()).toBe(303);
  expect(response.headers().location).toBe("http://127.0.0.1:3000/?auth=failed");
  const session = await request.get("/api/auth/session");
  expect(await session.json()).toMatchObject({ signed_in: false });
});
