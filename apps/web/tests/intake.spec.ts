import { expect, test } from "@playwright/test";

test("scope check traverses Next.js, FastAPI, and LangGraph without starting research", async ({ page }) => {
  const runtimeErrors: string[] = [];
  page.on("pageerror", error => runtimeErrors.push(error.message));
  await page.goto("/");
  await page.getByLabel("Decision title").fill("Database decision");
  await page.getByLabel("Candidates", { exact: true }).fill("Candidate A\nCandidate B");
  await page.getByLabel("Requirements", { exact: true }).fill("Self-hosting\nPython SDK");
  await page.getByRole("button", { name: "Check assessment scope" }).click();
  await expect(page.getByRole("heading", { name: "Scope validated" })).toBeVisible();
  await expect(page.getByText("No research has started. Scope validation does not save a draft.")).toBeVisible();
  expect(runtimeErrors).toEqual([]);
});

test("scope form fits narrow and wide screens", async ({ page }) => {
  await page.goto("/");
  for (const width of [320, 768, 1024, 1440]) {
    await page.setViewportSize({ width, height: 1000 });
    await expect(page.getByRole("button", { name: "Check assessment scope" })).toBeVisible();
    const bodyWidth = await page.evaluate(() => document.documentElement.scrollWidth);
    expect(bodyWidth).toBeLessThanOrEqual(width);
  }
  await page.screenshot({ path: "../../.cache/screenshots/intake-desktop.png", fullPage: true });
  await page.setViewportSize({ width: 320, height: 900 });
  await page.screenshot({ path: "../../.cache/screenshots/intake-mobile.png", fullPage: true });
});

test("invalid candidates surface an actionable error", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Decision title").fill("Database decision");
  await page.getByLabel("Candidates", { exact: true }).fill("Candidate A\ncandidate a");
  await page.getByLabel("Requirements", { exact: true }).fill("Self-hosting");
  await page.getByRole("button", { name: "Check assessment scope" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Check your inputs" }))
    .toContainText("distinct candidates");
});
