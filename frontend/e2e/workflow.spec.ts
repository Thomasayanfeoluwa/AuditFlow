import { expect, test } from "@playwright/test";

test("Sandbox sign-in, Pipeline, Chat confirmation card, Settings, and Audit Trail", async ({
  page,
}) => {
  await page.goto("/");

  // 1. Landing page -> click Get Started -> SignIn page
  await expect(
    page.getByText(/Never let a wrong or duplicate invoice hit your books/i)
  ).toBeVisible();
  await page.getByRole("button", { name: /Get Started/i }).first().click();

  // 2. Launch an isolated 3-use sandbox workspace (real POST /sandbox)
  await page.getByRole("button", { name: /Open Workspace/i }).click();

  // 3. Arrives at Inbox with live 0 / 3 usage meter visible
  await expect(
    page.getByRole("heading", { name: /Bills & Document Inbox/i })
  ).toBeVisible({ timeout: 15_000 });
  await expect(page.getByText("0 / 3")).toBeVisible();

  // 4. Navigate to Pipeline Overview (real GET /pipeline/overview)
  await page.getByRole("link", { name: "Pipeline" }).click();
  await expect(
    page.getByRole("heading", { name: /Verification Pipeline/i })
  ).toBeVisible();

  // 5. Navigate to Accounting Assistant -> mock only the LLM stream & confirm turn so CI needs no Gemini key
  await page.route("**/chat/threads/*/messages", async (route) => {
    const actionPayload = {
      id: "e2e-act-1",
      title: "Proposed Action: Approve Invoice",
      description: "Approve invoice INV-E2E-1 for Acme Corp.",
      targetRecord: "e2e-rec-1",
      status: "pending",
    };
    const sseBody = [
      `event: action\ndata: ${JSON.stringify({ action: actionPayload })}\n\n`,
      `event: delta\ndata: ${JSON.stringify({ text: "I prepared an approval action for confirmation." })}\n\n`,
      `event: done\ndata: ${JSON.stringify({
        thread_id: "e2e-thread",
        assistant_message_id: "e2e-msg-1",
        content: "I prepared an approval action for confirmation.",
        citations: [],
        proposed_actions: [actionPayload],
        tool_trace: [],
      })}\n\n`,
    ].join("");
    await route.fulfill({
      status: 200,
      headers: { "Content-Type": "text/event-stream" },
      body: sseBody,
    });
  });

  await page.route("**/chat/actions/e2e-act-1/confirm", async (route) => {
    await route.fulfill({
      status: 200,
      contentType: "application/json",
      body: JSON.stringify({
        status: "confirmed",
        action: {
          id: "e2e-act-1",
          title: "Proposed Action: Approve Invoice",
          description: "Approve invoice INV-E2E-1 for Acme Corp.",
          targetRecord: "e2e-rec-1",
          status: "confirmed",
        },
        record_id: "e2e-rec-1",
        record_status: "approved",
      }),
    });
  });

  await page.getByRole("link", { name: "Assistant" }).click();
  await expect(
    page.getByRole("heading", { name: /Accounting Assistant/i })
  ).toBeVisible();
  await page
    .getByPlaceholder(/Ask about your invoices/i)
    .fill("Propose approving invoice INV-E2E-1");
  await page.getByRole("button", { name: /Send/i }).click();
  await expect(
    page.getByText("Proposed Action: Approve Invoice")
  ).toBeVisible();
  await page.getByRole("button", { name: "Confirm" }).click();
  await expect(page.getByText("Status: confirmed")).toBeVisible();

  // 6. Navigate to Settings -> Integrations & Delivery
  await page.getByRole("link", { name: "Settings" }).click();
  await expect(
    page.getByRole("heading", { name: /Workspace Settings/i })
  ).toBeVisible();
  await page.getByRole("button", { name: /Integrations & Delivery/i }).click();
  await expect(page.getByText("Slack Notifications")).toBeVisible();

  // 7. Navigate to Audit Trail -> verify real sandbox audit row exists
  await page.getByRole("link", { name: "Audit Trail" }).click();
  await expect(
    page.getByRole("heading", { name: /Audit Trail/i })
  ).toBeVisible();
  await expect(page.getByText(/@sandbox\.ledgewise\.local/i).first()).toBeVisible();
});
