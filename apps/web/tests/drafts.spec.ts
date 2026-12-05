import { expect, test, type Page } from "@playwright/test";

const origin = process.env.BROWSER_TEST_ORIGIN ?? "http://127.0.0.1:3000";

async function signIn(page: Page, account = "Demo owner") {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await page.getByRole("link", { name: account, exact: true }).click();
  await expect(page.getByText(/Signed in as/)).toBeVisible();
}

test("signed-in user saves and reloads a draft through the real API and database", async ({ page, context }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await signIn(page);
  const name = `Application ${crypto.randomUUID()}`;
  await page.getByLabel("New project name").fill(name);
  await page.getByRole("button", { name: "Create project", exact: true }).click();
  await expect(page.getByLabel("Project", { exact: true })).toContainText(name);
  await page.getByLabel("Decision title").fill("Choose a data platform");
  await page.getByLabel("Candidates", { exact: true }).fill("Candidate A\nCandidate B");
  await page.getByLabel("Requirements", { exact: true }).fill("Self-hosting\nPython SDK");
  await page.getByRole("button", { name: "Save new draft" }).click();
  await expect(page.getByRole("status").filter({ hasText: "Draft saved" })).toBeVisible();
  await page.reload();
  await page.getByLabel("Project", { exact: true }).selectOption({ label: name });
  await page.getByRole("button", { name: "Open Choose a data platform" }).click();
  const detail = page.getByRole("region", { name: "Saved draft detail" });
  await expect(detail).toContainText("Self-hosting");
  await expect(detail).toContainText("Python SDK");
  await expect(detail).toContainText("requirement-1");
  const projectId = await page.getByLabel("Project", { exact: true }).inputValue();
  const listed = await context.request.get(`/api/workspace/projects/${projectId}/assessments`);
  const draftId = (await listed.json()).items[0].id as string;
  const cookies = (await context.cookies()).filter(c => c.name.startsWith("sb-"));
  expect(cookies.length).toBeGreaterThan(0);
  expect(cookies.every(c => c.httpOnly && c.sameSite === "Lax")).toBe(true);
  expect(await page.evaluate(() => document.cookie)).not.toContain("sb-");
  expect(await page.evaluate(() => Object.keys(localStorage))).toEqual([]);
  for (const width of [320, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    expect(await page.evaluate(() => document.documentElement.scrollWidth)).toBeLessThanOrEqual(width);
  }
  await page.screenshot({ path: "../../.cache/screenshots/drafts-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 320, height: 1000 });
  await page.screenshot({ path: "../../.cache/screenshots/drafts-mobile.png", fullPage: true });
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("button", { name: "Sign in with GitHub" })).toBeVisible();
  await expect(detail).toHaveCount(0);
  await signIn(page, "Other owner");
  await expect(page.getByLabel("Project", { exact: true }).locator("option").filter({ hasText: name })).toHaveCount(0);
  expect((await context.request.get(`/api/workspace/assessments/${draftId}`)).status()).toBe(404);
  expect((await context.request.get(`/api/workspace/projects/${projectId}/assessments`)).status()).toBe(404);
  expect(errors).toEqual([]);
});

test("server refreshes an expiring session before a protected request", async ({ page, context }) => {
  await signIn(page, "Expiring owner");
  expect((await context.request.get("/api/workspace/projects")).status()).toBe(200);
  const stats = await context.request.get("http://127.0.0.1:8001/fixture/refresh-count");
  expect((await stats.json()).count).toBeGreaterThan(0);
});

test("opening a saved scope preserves custom IDs and preference flags", async ({ page, context }) => {
  await signIn(page);
  const created = await context.request.post("/api/workspace/projects", {
    headers: { Origin: origin }, data: { name: `Preferences ${crypto.randomUUID()}` },
  });
  expect(created.status()).toBe(201);
  const project = await created.json();
  const saved = await context.request.post(`/api/workspace/projects/${project.id}/assessments`, {
    headers: { Origin: origin }, data: {
      title: "Preference scope", entry_point: "existing_stack", candidates: ["Current", "Alternative"],
      requirements: [{ id: "preferred-sdk", statement: "Typed SDK", hard_constraint: false }],
    },
  });
  expect(saved.status()).toBe(201);
  await page.reload();
  await page.getByLabel("Project", { exact: true }).selectOption(project.id);
  await page.getByRole("button", { name: "Open Preference scope" }).click();
  await expect(page.getByRole("region", { name: "Saved draft detail" })).toContainText("preferred-sdk: Typed SDK (preference)");
  await expect(page.getByLabel("Decision title")).toHaveValue("");
});

test("a failed save stays explicit and is not retried automatically", async ({ page }) => {
  await signIn(page);
  await page.getByLabel("New project name").fill(`Failure ${crypto.randomUUID()}`);
  await page.getByRole("button", { name: "Create project", exact: true }).click();
  await expect(page.getByLabel("Project", { exact: true })).toHaveValue(/[a-f0-9-]{36}/);
  await page.getByLabel("Decision title").fill("Failure handling");
  await page.getByLabel("Candidates", { exact: true }).fill("A\nB");
  await page.getByLabel("Requirements", { exact: true }).fill("Public documentation");
  let requests = 0;
  await page.route("**/api/workspace/projects/*/assessments", async route => {
    if (route.request().method() !== "POST") return route.continue();
    requests++;
    await route.fulfill({ status: 503, json: { detail: "Unavailable" } });
  });
  await page.getByRole("button", { name: "Save new draft" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Reload saved drafts before retrying" })).toBeVisible();
  expect(requests).toBe(1);
  await expect(page.getByText("Draft saved.", { exact: false })).toHaveCount(0);
});
