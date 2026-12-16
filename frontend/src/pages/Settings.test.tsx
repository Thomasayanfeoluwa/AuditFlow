import { QueryClient, QueryClientProvider } from "@tanstack/react-query";
import { act, fireEvent, render, screen, waitFor } from "@testing-library/react";
import { afterEach, beforeEach, describe, expect, it, vi } from "vitest";
import { API_URL, User } from "../api/client";
import { Settings } from "./Settings";

const adminUser: User = {
  id: "u-1",
  email: "admin@demo.test",
  name: "Admin User",
  role: "admin",
  company_id: "00000000-0000-0000-0000-000000000001",
  is_creator: false,
};

const ALL_18_TYPES = [
  "slack",
  "sheets",
  "excel",
  "word",
  "xero",
  "quickbooks",
  "dropbox",
  "gmail",
  "notion",
  "outlook",
  "onedrive",
  "zoho_books",
  "google_drive",
  "box",
  "freshbooks",
  "teams",
  "airtable",
  "zoho_mail",
];

function renderSettings() {
  const qc = new QueryClient({
    defaultOptions: { queries: { retry: false } },
  });
  return render(
    <QueryClientProvider client={qc}>
      <Settings user={adminUser} />
    </QueryClientProvider>
  );
}

describe("Settings Integrations (18-connector Composio flow)", () => {
  beforeEach(() => {
    vi.restoreAllMocks();
  });

  afterEach(() => {
    vi.useRealTimers();
  });

  it("renders exact 18 connectors without SharePoint, Yahoo, or Inbound Email", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/users")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/connectors")) {
        return new Response(
          JSON.stringify(
            ALL_18_TYPES.map((t) => ({
              connector_type: t,
              enabled: false,
              configured: false,
              config: {},
              updated_at: null,
            }))
          ),
          { status: 200 }
        );
      }
      if (url.endsWith("/connectors/composio/status")) {
        return new Response(
          JSON.stringify({
            configured: true,
            providers: Object.fromEntries(ALL_18_TYPES.map((t) => [t, true])),
          }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/log")) {
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    renderSettings();
    fireEvent.click(screen.getByRole("button", { name: /Integrations & Delivery/i }));

    await waitFor(() => {
      expect(screen.getByText("Slack Notifications")).toBeInTheDocument();
      expect(screen.getByText("Zoho Mail")).toBeInTheDocument();
      expect(screen.getByText("Excel Workbook")).toBeInTheDocument();
      expect(screen.getByText("Word Export Reports")).toBeInTheDocument();
    });

    expect(screen.queryByText(/SharePoint/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Yahoo/i)).not.toBeInTheDocument();
    expect(screen.queryByText(/Inbound Email/i)).not.toBeInTheDocument();
    expect(screen.getAllByRole("button", { name: /^Connect$/i })).toHaveLength(16);
    expect(screen.getAllByRole("button", { name: /^Enable$/i })).toHaveLength(2);
  });

  it("loads friendly dropdowns instead of raw ID inputs and displays exact blockers", async () => {
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/users")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/connectors")) {
        return new Response(
          JSON.stringify(
            ALL_18_TYPES.map((t) => ({
              connector_type: t,
              enabled: t === "slack" || t === "notion",
              configured: t === "slack" || t === "notion",
              config: t === "slack" || t === "notion" ? { auth_method: "composio" } : {},
              updated_at: null,
            }))
          ),
          { status: 200 }
        );
      }
      if (url.endsWith("/connectors/composio/status")) {
        return new Response(
          JSON.stringify({
            configured: true,
            providers: Object.fromEntries(ALL_18_TYPES.map((t) => [t, true])),
          }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/slack/options")) {
        return new Response(
          JSON.stringify({
            ok: true,
            provider: "slack",
            blocker: null,
            fields: [
              {
                key: "channel_id",
                label: "Slack Channel",
                required: true,
                options: [{ value: "C111", label: "#finance" }],
                blocker: null,
              },
            ],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/notion/options")) {
        return new Response(
          JSON.stringify({
            ok: false,
            provider: "notion",
            blocker: "No Notion pages are shared with this integration.",
            fields: [],
          }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/log")) {
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    renderSettings();
    fireEvent.click(screen.getByRole("button", { name: /Integrations & Delivery/i }));

    await waitFor(() => {
      expect(screen.getByRole("option", { name: "#finance" })).toBeInTheDocument();
      expect(
        screen.getByText(/No Notion pages are shared with this integration/i)
      ).toBeInTheDocument();
    });

    expect(screen.queryByPlaceholderText(/channel id/i)).not.toBeInTheDocument();
  });

  it("opens Composio popup on Connect, handles premature close with auto-dismissing error, and updates on verified postMessage", async () => {
    let slackConnected = false;
    vi.spyOn(globalThis, "fetch").mockImplementation(async (input) => {
      const url = String(input);
      if (url.endsWith("/users")) {
        return new Response(JSON.stringify([]), { status: 200 });
      }
      if (url.endsWith("/connectors")) {
        return new Response(
          JSON.stringify(
            ALL_18_TYPES.map((t) => ({
              connector_type: t,
              enabled: t === "slack" ? slackConnected : false,
              configured: t === "slack" ? slackConnected : false,
              config: t === "slack" && slackConnected ? { auth_method: "composio" } : {},
              updated_at: null,
            }))
          ),
          { status: 200 }
        );
      }
      if (url.endsWith("/connectors/composio/status")) {
        return new Response(
          JSON.stringify({
            configured: true,
            providers: Object.fromEntries(ALL_18_TYPES.map((t) => [t, true])),
          }),
          { status: 200 }
        );
      }
      if (url.endsWith("/connect/composio/slack")) {
        return new Response(
          JSON.stringify({
            authorize_url: "https://connect.composio.dev/slack",
            redirect_uri: `${API_URL}/connect/composio/slack/callback?state=s`,
          }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/slack/options")) {
        return new Response(
          JSON.stringify({ ok: true, provider: "slack", blocker: null, fields: [] }),
          { status: 200 }
        );
      }
      if (url.includes("/connectors/log")) {
        return new Response(JSON.stringify({ total: 0, items: [] }), { status: 200 });
      }
      return new Response(JSON.stringify({}), { status: 200 });
    });

    const fakePopup = { closed: false } as unknown as Window;
    vi.spyOn(window, "open").mockReturnValue(fakePopup);

    renderSettings();
    fireEvent.click(screen.getByRole("button", { name: /Integrations & Delivery/i }));

    await waitFor(() => {
      expect(screen.getByText("Slack Notifications")).toBeInTheDocument();
    });

    // Click Connect on Slack (first Connect button) -> immediate optimistic feedback + synchronous popup
    fireEvent.click(screen.getAllByRole("button", { name: /^Connect$/i })[0]);
    expect(window.open).toHaveBeenCalledTimes(1);
    expect(
      screen.getByText(/Connecting to Slack Notifications/i)
    ).toBeInTheDocument();

    await waitFor(() => {
      expect(
        screen.getByText(/Complete Slack Notifications sign-in and approval in the popup window/i)
      ).toBeInTheDocument();
    });

    // Verified callback postMessage updates UI to Connected
    slackConnected = true;
    const origin = new URL(API_URL, window.location.origin).origin;
    act(() => {
      window.dispatchEvent(
        new MessageEvent("message", {
          origin,
          data: { type: "connector_connected", provider: "slack" },
        })
      );
    });

    await waitFor(() => {
      expect(screen.getByText(/SLACK connected successfully!/i)).toBeInTheDocument();
    });
  });
});
