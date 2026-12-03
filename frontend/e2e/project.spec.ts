import { expect, test } from "@playwright/test";
import { fileURLToPath } from "node:url";
import { join } from "node:path";

const screenshots = process.env.P02_SCREENSHOT_DIR || fileURLToPath(new URL("../../docs/screenshots", import.meta.url));

test("sends prompts through the adapter and documents the running application", async ({ page }) => {
  const key = process.env.P02_API_KEY;
  if (!key) throw new Error("P02_API_KEY is required for end-to-end testing");
  const failures: string[] = [];
  page.on("pageerror", (error) => failures.push(error.message));

  await page.goto("/");
  await page.getByLabel("API key", { exact: true }).fill(key);
  await page.getByRole("button", { name: "Connect", exact: true }).click();
  await expect(page.getByText("Connected workspace")).toBeVisible();

  // Main working view: fixture success with normalised output, latency and usage.
  const first = page.waitForResponse((response) =>
    response.request().method() === "POST" && new URL(response.url()).pathname === "/api/v1/generations");
  await page.getByRole("button", { name: "Send through adapter", exact: true }).click();
  expect((await first).status()).toBe(201);
  await expect(page.locator(".evidence-panel .status-succeeded")).toBeVisible({ timeout: 15000 });
  await expect(page.getByLabel("Normalised output")).toContainText("Fixture reply");
  await expect(page.locator(".mini-metrics")).toContainText("end-to-end latency");
  await page.screenshot({ path: join(screenshots, "workbench.png"), fullPage: true });

  // Injected rate limit: one failed attempt, one retry, then success.
  await page.getByLabel("Injected scenario").selectOption("rate_limited_once");
  await page.getByRole("button", { name: "Send through adapter", exact: true }).click();
  await expect(page.locator(".evidence-list")).toContainText("rate_limit, retried after", { timeout: 15000 });
  await expect(page.locator(".evidence-panel .status-succeeded")).toBeVisible();
  await page.getByLabel("Injected scenario").selectOption("none");

  // Capability gap: a scenario requires fault_injection, which Azure does not offer.
  await page.getByRole("radio", { name: /Azure OpenAI/ }).click();
  await page.getByLabel("Injected scenario").selectOption("server_error");
  await page.getByRole("button", { name: "Send through adapter", exact: true }).click();
  await expect(page.locator(".error-card")).toContainText("capability_unsupported", { timeout: 15000 });
  await expect(page.locator(".error-card")).toContainText("CAPABILITY_UNSUPPORTED");
  await page.getByLabel("Injected scenario").selectOption("none");
  await page.getByRole("radio", { name: /Fixture/ }).click();

  await page.getByRole("button", { name: "Invocation History", exact: true }).click();
  await expect(page.locator(".history-table tbody tr")).not.toHaveCount(0);
  await page.screenshot({ path: join(screenshots, "invocation-history.png"), fullPage: true });

  await page.getByRole("button", { name: "About this Project", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Provider-neutral by construction" })).toBeVisible();
  await page.screenshot({ path: join(screenshots, "knowledge-base.png"), fullPage: true });

  await page.getByRole("button", { name: "Code Explained", exact: true }).click();
  await expect(page.locator(".source-code")).toContainText("Versioned request, response");
  await page.locator(".tabs").getByRole("button", { name: "service.py", exact: true }).click();
  await expect(page.locator(".source-code")).toContainText("async def execute");
  await page.locator(".tabs").getByRole("button", { name: "azure_openai.py", exact: true }).click();
  await expect(page.locator(".source-code")).toContainText("AzureChatOpenAI");
  await page.screenshot({ path: join(screenshots, "code-explained.png"), fullPage: true });

  await page.getByRole("button", { name: "Tools & Frameworks", exact: true }).click();
  await expect(page.getByRole("heading", { name: "LangChain AzureChatOpenAI", exact: true })).toBeVisible();
  await page.getByRole("button", { name: "Term Glossary", exact: true }).click();
  await expect(page.getByRole("heading", { name: "Unknown remote outcome", exact: true })).toBeVisible();

  await page.getByRole("button", { name: "API Explorer", exact: true }).click();
  await expect(page.locator(".api-list")).toContainText("/api/v1/generations");
  await expect(page.locator(".taxonomy")).toContainText("rate_limit");
  await page.getByRole("button", { name: "Show interactive Swagger" }).click();
  await expect(page.frameLocator("iframe").locator(".swagger-ui")).toBeVisible();
  await page.screenshot({ path: join(screenshots, "api-explorer.png"), fullPage: true });

  await page.getByRole("button", { name: "Check My Understanding", exact: true }).click();
  for (const track of ["Adapter Contract", "Capabilities & Errors", "Retries & Budgets", "Operations & Code"]) {
    await page.locator(".tabs").getByRole("button", { name: track, exact: true }).click();
    await expect(page.locator(".question")).toHaveCount(7);
  }
  await page.locator(".tabs").getByRole("button", { name: "Adapter Contract", exact: true }).click();
  await page.screenshot({ path: join(screenshots, "understanding.png"), fullPage: true });

  await page.setViewportSize({ width: 390, height: 844 });
  await page.getByRole("button", { name: "Model Workbench", exact: true }).click();
  expect(await page.evaluate(() => document.documentElement.scrollWidth <= innerWidth)).toBe(true);
  await page.screenshot({ path: join(screenshots, "mobile.png"), fullPage: true });
  await page.setViewportSize({ width: 1440, height: 1100 });

  await page.getByRole("button", { name: "Disconnect", exact: true }).click();
  await expect(page.getByLabel("API key", { exact: true })).toBeVisible();
  expect(failures).toEqual([]);
});
