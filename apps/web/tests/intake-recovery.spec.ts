import { expect, test } from "@playwright/test";

test("unsaved scope survives GitHub sign-in with exact partial inputs", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Decision title").fill("Observability for our AI product");
  await page.getByLabel("Starting point").selectOption("existing_stack");
  const candidates = "  Platform A\nPlatform B\nPlatform C  ";
  const requirements = "OpenTelemetry support\n\nBudget under $50\nPublic security docs\nPython SDK";
  await page.getByLabel("Candidates", { exact: true }).fill(candidates);
  await page.getByLabel("Requirements", { exact: true }).fill(requirements);
  await page.getByRole("button", { name: "Check assessment scope" }).click();
  await expect(page.getByRole("heading", { name: "Scope validated" })).toBeVisible();
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await page.getByRole("link", { name: "Demo owner", exact: true }).click();
  await expect(page.getByText(/Signed in as/)).toBeVisible();
  await expect(page.getByLabel("Decision title")).toHaveValue("Observability for our AI product");
  await expect(page.getByLabel("Starting point")).toHaveValue("existing_stack");
  await expect(page.getByLabel("Candidates", { exact: true })).toHaveValue(candidates);
  await expect(page.getByLabel("Requirements", { exact: true })).toHaveValue(requirements);
  await expect(page.getByText("Your unsaved scope was restored. Save a draft to keep it in your project.")).toBeVisible();
  await expect(page.getByRole("heading", { name: "Scope validated" })).toHaveCount(0);
  expect(await page.evaluate(() => sessionStorage.getItem("techdiligence:sign-in-scope:v1"))).toBeNull();
});

test("cancelled sign-in restores incomplete input without requiring validation", async ({ page }) => {
  await page.goto("/");
  await page.getByLabel("Decision title").fill("Unfinished scope");
  await page.getByLabel("Candidates", { exact: true }).fill("Only one candidate so far");
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await expect(page.getByRole("heading", { name: "Synthetic sign-in fixture" })).toBeVisible();
  await page.goto("/?auth=failed");
  await expect(page.getByLabel("Decision title")).toHaveValue("Unfinished scope");
  await expect(page.getByLabel("Candidates", { exact: true })).toHaveValue("Only one candidate so far");
  await expect(page.getByLabel("Requirements", { exact: true })).toHaveValue("");
});

for (const [name, raw] of [
  ["malformed", "{broken"],
  ["expired", JSON.stringify({ version: 1, saved_at: Date.now() - 31 * 60 * 1000,
    title: "Old scope", entry_point: "comparison", candidates: "A\nB", requirements: "SDK" })],
  ["invalid shape", JSON.stringify({ version: 1, saved_at: Date.now(),
    title: { unsafe: true }, entry_point: "comparison", candidates: "A\nB", requirements: "SDK" })],
]) {
  test(`${name} recovery data is discarded without populating the form`, async ({ page }) => {
    await page.addInitScript(value => sessionStorage.setItem("techdiligence:sign-in-scope:v1", value), raw);
    await page.goto("/");
    await expect(page.getByRole("button", { name: "Sign in with GitHub" })).toBeVisible();
    await expect(page.getByLabel("Decision title")).toHaveValue("");
    await expect(page.getByText("Your unsaved scope was restored. Save a draft to keep it in your project.")).toBeHidden();
    expect(await page.evaluate(() => sessionStorage.getItem("techdiligence:sign-in-scope:v1"))).toBeNull();
  });
}

test("blocked temporary storage prevents sign-in from discarding inputs", async ({ page }) => {
  await page.addInitScript(() => {
    Storage.prototype.setItem = () => { throw new DOMException("Storage blocked", "SecurityError"); };
  });
  await page.goto("/");
  await page.getByLabel("Decision title").fill("Still being written");
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await expect(page.getByRole("alert").filter({ hasText: "Could not preserve your scope" })).toBeVisible();
  await expect(page.getByLabel("Decision title")).toHaveValue("Still being written");
});

test("empty scope can sign in even when temporary storage is blocked", async ({ page }) => {
  await page.addInitScript(() => {
    Storage.prototype.setItem = Storage.prototype.removeItem = () => { throw new DOMException("Storage blocked", "SecurityError"); };
  });
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await expect(page.getByRole("heading", { name: "Synthetic sign-in fixture" })).toBeVisible();
});
