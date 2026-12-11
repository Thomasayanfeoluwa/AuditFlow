import { expect, test } from "@playwright/test";

test("Sandbox sign-in, Team & Plugins settings, Pipeline, Chat, and Audit Trail", async ({
  page,
}) => {
  await page.goto("/");

  // Launch an isolated 3-use sandbox workspace (no exposed passwords)
  await expect(page.getByText("Intelligent invoice verification")).toBeVisible();
  await page.getByRole("button", { name: /Launch Sandbox/i }).click();

  // Arrives at Inbox with live 0 / 3 usage meter visible
  await expect(
    page.getByRole("heading", { name: /Inbox & Upload/i })
  ).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("0 / 3")).toBeVisible();

  // Navigate to Pipeline Overview
  await page.getByRole("link", { name: "Pipeline" }).click();
  await expect(
    page.getByRole("heading", { name: /Pipeline View/i })
  ).toBeVisible();

  // Navigate to Chat Assistant and test Confirmation Card
  await page.getByRole("link", { name: "Chat" }).click();
  await expect(page.getByText("Ledgewise Assistant")).toBeVisible();
  await page
    .getByPlaceholder(/Ask about your invoices/i)
    .fill("Propose approving the invoice for review");
  await page.getByRole("button", { name: /Send/i }).click();
  await expect(
    page.getByText("Proposed Action: Review Decision")
  ).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText("Status: confirmed")).toBeVisible();

  // Navigate to Settings -> verify Team & Plugins tabs
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(
    page.getByRole("heading", { name: /Workspace Settings/i })
  ).toBeVisible();
  await page.getByRole("button", { name: /Plugins & Connectors/i }).click();
  await expect(page.getByText("Slack Notifications")).toBeVisible();

  // Navigate to Audit Trail
  await page.getByRole("link", { name: "Audit Trail" }).click();
  await expect(
    page.getByRole("heading", { name: /Audit Trail/i })
  ).toBeVisible();
});