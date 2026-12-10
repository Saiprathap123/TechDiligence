import { readFileSync } from "node:fs";
import { expect, test, type Page } from "@playwright/test";

async function signIn(page: Page, account = "Demo owner") {
  await page.goto("/");
  await page.getByRole("button", { name: "Sign in with GitHub" }).click();
  await page.getByRole("link", { name: account, exact: true }).click();
  await expect(page.getByText(/Signed in as/)).toBeVisible();
}

async function send(page: Page, text: string) {
  await page.getByLabel("Message", { exact: true }).fill(text);
  await page.getByRole("button", { name: "Send message" }).click();
}

test("guest sees real processing before a validated answer, with no saved history", async ({ page }) => {
  const errors: string[] = [];
  page.on("pageerror", error => errors.push(error.message));
  await page.goto("/");
  await send(page, "Compare databases for a Python application");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Understanding your request", { timeout: 15000 });
  await expect(page.getByRole("button", { name: "Stop response" })).toBeVisible();
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText("do you prefer?");
  await send(page, "Self-hosted only");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  const storage = await page.evaluate(() => ({ local: { ...localStorage }, session: { ...sessionStorage } }));
  expect(JSON.stringify(storage)).not.toContain("Self-hosted only");
  await page.reload();
  await expect(page.getByRole("region", { name: "Conversation messages" })).not.toContainText("Self-hosted only");
  expect(errors).toEqual([]);
});

test("signed-in history is automatic, reloadable, and owner isolated", async ({ page, browser }) => {
  await signIn(page);
  const title = `Database comparison ${crypto.randomUUID()}`;
  await send(page, title);
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  const history = page.getByRole("complementary", { name: "Conversations" });
  await expect(history.getByRole("button", { name: title, exact: true })).toBeVisible();
  const ownHistory = await (await page.request.get("/api/chat/conversations")).json();
  const id = ownHistory.items.find((item: { title: string }) => item.title === title).id;
  await page.reload();
  await history.getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText(title);
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText("do you prefer?");
  const otherContext = await browser.newContext();
  const other = await otherContext.newPage();
  try {
    await signIn(other, "Other owner");
    await expect(other.getByRole("complementary")).not.toContainText(title);
    expect((await other.request.get(`/api/chat/conversations/${id}`)).status()).toBe(404);
  } finally { await otherContext.close(); }
  await page.getByRole("button", { name: "Sign out", exact: true }).click();
  await expect(page.getByRole("region", { name: "Conversation messages" })).not.toContainText(title);
  expect((await page.request.get(`/api/chat/conversations/${id}`)).status()).toBe(401);
});

test("stop and provider failure remain visibly incomplete", async ({ page }) => {
  let calls = 0;
  page.on("request", request => { if (request.url().endsWith("/api/chat/stream")) calls++; });
  await page.goto("/");
  await send(page, "fixture slow response");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Understanding your request");
  await page.getByRole("button", { name: "Stop response" }).click();
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response stopped");
  await expect(page.getByRole("alert", { name: "Chat error" })).toContainText("incomplete");
  await expect(page.getByLabel("Message", { exact: true })).toHaveValue("fixture slow response");
  expect(calls).toBe(1);
  await page.getByRole("button", { name: "New chat", exact: true }).click();
  await send(page, "fixture provider failure");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response failed");
  await expect(page.getByRole("alert", { name: "Chat error" })).toContainText("could not");
  await expect(page.getByRole("region", { name: "Conversation messages" })).not.toContainText("sensitive");
});

test("session refresh stays inside HttpOnly cookies", async ({ page, context }) => {
  await signIn(page, "Expiring owner");
  await send(page, "Refresh test application");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  const cookies = await context.cookies();
  expect(cookies.filter(cookie => cookie.name.includes("auth-token")).length).toBeGreaterThan(0);
  expect(cookies.filter(cookie => cookie.name.includes("auth-token")).every(cookie => cookie.httpOnly)).toBe(true);
});

test("model-generated understanding is confirmed without appending approval as a requirement", async ({ page }) => {
  await page.goto("/");
  await send(page, "fixture summarize an observability decision for our application");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await expect(page.getByRole("status", { name: "Assessment state" })).toContainText("ready for your review");
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText("Here's what I understand");
  await send(page, "fixture confirm the reviewed understanding");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await expect(page.getByRole("status", { name: "Assessment state" })).toContainText("Requirements confirmed");
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText("comparison is ready");
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Requirement comparison" })).toContainText("unknown");
  await page.getByText("Verification and evidence", { exact: true }).first().click();
  await expect(page.getByRole("blockquote").first()).toContainText("Self-hosting is supported.");
  await expect(page.locator("a.cite").first()).toBeVisible();
  const [file] = await Promise.all([
    page.waitForEvent("download"),
    page.getByRole("group", { name: "Download this report" }).getByRole("button", { name: "PDF" }).click(),
  ]);
  expect(file.suggestedFilename()).toBe("technology-decision-report.pdf");
  expect(readFileSync((await file.path())!).subarray(0, 4).toString()).toBe("%PDF");
  await page.getByText("Agent activity", { exact: false }).click();
  await expect(page.getByText("Lead agent: planning candidate research", { exact: true })).toBeVisible();
  const replies = page.locator("article.assistant");
  await expect(replies.last()).not.toContainText("fixture confirm");
  await page.setViewportSize({ width: 320, height: 900 });
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: "test-results/evidence-report-320.png", fullPage: true });
});

test("signed-in evidence report reloads with its bound human acceptance", async ({ page }) => {
  await signIn(page);
  const title = `fixture summarize report ${crypto.randomUUID()}`;
  await send(page, title);
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await send(page, "fixture confirm requirements");
  // Signed in, the run stops to ask about the candidates it chose, then carries on.
  await expect(page.getByRole("form", { name: "Question from the agent" })).toBeVisible();
  await page.getByRole("button", { name: "Send answers" }).click();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await send(page, "fixture confirm report acceptance");
  await expect(page.getByRole("status", { name: "Assessment state" })).toContainText("Comparison accepted");
  await page.reload();
  await page.getByRole("complementary", { name: "Conversations" }).getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(page.getByText("Accepted by you.", { exact: false })).toBeVisible();
});

test("failed verification is visibly incomplete with a safe quota explanation", async ({ page }) => {
  await page.goto("/");
  await send(page, "fixture summarize fixture verification quota");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Understanding your request", { timeout: 15000 });
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await send(page, "fixture confirm requirements");
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Research incomplete");
  await expect(page.locator(".evidence-report")).toContainText("Research incomplete");
  await expect(page.locator(".evidence-report details[open]").last()).toContainText("quota");
  await expect(page.locator(".evidence-report")).not.toContainText("private fixture diagnostic");
  await expect(page.locator("article.assistant").last()).toContainText("partial research");
});

test("rejected submissions keep the message available for correction", async ({ page }) => {
  await page.goto("/");
  await page.route("**/api/chat/stream", route => route.fulfill({
    status: 422, contentType: "application/json", body: JSON.stringify({ detail: "Conversation limit reached" }),
  }));
  const message = "Please keep this requirement available";
  await send(page, message);
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response failed");
  await expect(page.getByLabel("Message", { exact: true })).toHaveValue(message);
  await expect(page.getByRole("region", { name: "Conversation messages" })).not.toContainText(message);
});

for (const width of [320, 768, 1024, 1440]) {
  test(`chat fits a ${width}px screen`, async ({ page }) => {
    await page.setViewportSize({ width, height: 900 });
    await page.goto("/");
    await expect(page.getByLabel("Message", { exact: true })).toBeVisible();
    expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
    if (width === 320 || width === 1440) {
      await page.screenshot({ path: `test-results/chat-${width}.png`, fullPage: true });
    }
  });
}

test("a run asks which candidates to research, survives a reload while waiting, and continues from the answer", async ({ page }) => {
  await signIn(page);
  const title = `fixture summarize question ${crypto.randomUUID()}`;
  await send(page, title);
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await send(page, "fixture confirm requirements");
  const card = page.getByRole("form", { name: "Question from the agent" });
  await expect(card).toBeVisible();
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Waiting for your answer");
  await expect(card).toContainText("I chose these candidates to compare");
  await expect(card.getByRole("checkbox", { name: "v1" })).toBeChecked();
  await expect(card.getByRole("checkbox", { name: "v2" })).toBeChecked();
  await expect(card).toContainText("If you skip: All of them are researched.");
  // While a question is open the message box waits for it.
  await expect(page.getByLabel("Message", { exact: true })).toBeDisabled();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toHaveCount(0);

  // The question is part of the saved conversation, not only of this page.
  await page.reload();
  await page.getByRole("complementary", { name: "Conversations" }).getByRole("button", { name: title, exact: true }).click();
  await expect(card).toBeVisible();
  await expect(page.getByRole("button", { name: "Resume where it stopped" })).toHaveCount(0);

  await card.getByRole("checkbox", { name: "v2" }).uncheck();
  await card.getByLabel("Add others (comma separated)").fill("Acme Cloud");
  await card.getByRole("button", { name: "Send answers" }).click();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await expect(card).toHaveCount(0);
  const transcript = page.getByRole("region", { name: "Conversation messages" });
  await expect(transcript).toContainText("Candidates: v1; Acme Cloud");
  await expect(page.locator(".evidence-report")).toContainText("Acme Cloud");
  await expect(page.locator(".evidence-report")).not.toContainText("v2");
  await expect(page.getByLabel("Message", { exact: true })).toBeEnabled();

  // After a reload the answer and the report are still there, and nothing is asked again.
  await page.reload();
  await page.getByRole("complementary", { name: "Conversations" }).getByRole("button", { name: title, exact: true }).click();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(transcript).toContainText("Candidates: v1; Acme Cloud");
  await expect(card).toHaveCount(0);
});

test("skipping the question researches the candidates as planned", async ({ page }) => {
  await signIn(page);
  await send(page, `fixture summarize skip ${crypto.randomUUID()}`);
  await expect(page.getByRole("status", { name: "Agent status" })).toHaveText("Response complete");
  await send(page, "fixture confirm requirements");
  await page.getByRole("form", { name: "Question from the agent" }).getByRole("button", { name: "Skip" }).click();
  await expect(page.getByRole("heading", { name: "Evidence comparison", exact: true })).toBeVisible();
  await expect(page.getByRole("region", { name: "Conversation messages" })).toContainText("Candidates: skipped");
  await expect(page.locator(".evidence-report")).toContainText("v2");
});
