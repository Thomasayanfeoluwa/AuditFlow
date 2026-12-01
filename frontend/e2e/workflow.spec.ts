import { expect, test } from "@playwright/test";

test("Sign in, navigate Inbox, Pipeline, Chat, and Audit Trail", async ({
  page,
}) => {
  await page.goto("/");

  // Sign in using the Admin demo quick-sign-in card
  await expect(page.getByText("Sign in to AuditFlow")).toBeVisible();
  await page.getByRole("button", { name: /Amara Okafor/i }).click();

  // Arrives at Inbox
  await expect(
    page.getByRole("heading", { name: /Inbox & Upload/i })
  ).toBeVisible();
  await expect(page.getByText("Demo data only")).toBeVisible();

  // Navigate to Pipeline Overview
  await page.getByRole("link", { name: "Pipeline" }).click();
  await expect(
    page.getByRole("heading", { name: /Pipeline View/i })
  ).toBeVisible();

  // Navigate to Chat Assistant
  await page.getByRole("link", { name: "Chat" }).click();
  await expect(page.getByText("AuditFlow Assistant")).toBeVisible();

  // Propose an action in Chat and confirm the Confirmation Card appears
  await page
    .getByPlaceholder(/Ask about your invoices/i)
    .fill("Propose approving the invoice for review");
  await page.getByRole("button", { name: /Send/i }).click();
  await expect(
    page.getByText("Proposed Action: Review Decision")
  ).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText("Status: confirmed")).toBeVisible();

  // Navigate to Audit Trail
  await page.getByRole("link", { name: "Audit Trail" }).click();
  await expect(
    page.getByRole("heading", { name: /Audit Trail/i })
  ).toBeVisible();
});