import { useEffect, useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Check,
  CheckCircle2,
  Copy,
  Cpu,
  Crown,
  ExternalLink,
  Loader2,
  Plug,
  RefreshCw,
  RotateCw,
  Shield,
  Trash2,
  UserPlus,
  Users,
} from "lucide-react";
import {
  activateInboundEmail,
  ConnectorInfo,
  ConnectorType,
  createTeamUser,
  disconnectConnector,
  fetchComposioStatus,
  fetchConnectorLogs,
  fetchConnectors,
  fetchCreatorOverview,
  fetchUsers,
  OAuthConnectorProvider,
  retryConnectorLogEntry,
  Role,
  startConnectorOAuth,
  syncConnector,
  testConnector,
  updateConnector,
  updateTeamUser,
  User,
} from "../api/client";
import { ConnectorBrandKey, ConnectorLogo } from "../components/ConnectorLogo";
import { useAutoDismiss } from "../hooks/useAutoDismiss";

interface SettingsProps {
  user: User;
}

type SettingsTab = "team" | "plugins" | "system" | "creator";

interface IntegrationDisplayItem {
  key: string;
  backendType: ConnectorType;
  brand: ConnectorBrandKey;
  title: string;
  category: "accounting" | "communication" | "storage" | "email";
  desc: string;
  isOAuth?: boolean;
  oauthProvider?: OAuthConnectorProvider;
  composioProvider?: OAuthConnectorProvider;
  canSync?: boolean;
  syncSource?:
    | "outlook"
    | "onedrive"
    | "sharepoint"
    | "dropbox"
    | "gmail"
    | "google_drive"
    | "box"
    | "zoho_mail";
  isEmailForwarding?: boolean;
  emailProvider?: "Gmail" | "Yahoo Mail" | "Zoho Mail";
}

const INTEGRATIONS_CATALOG: IntegrationDisplayItem[] = [
  {
    key: "slack",
    backendType: "slack",
    brand: "slack",
    title: "Slack Notifications",
    category: "communication",
    desc: "Post invoice review alerts, approval summaries, and delivery alerts to your finance channel.",
    isOAuth: true,
    oauthProvider: "slack",
    composioProvider: "slack",
  },
  {
    key: "sheets",
    backendType: "sheets",
    brand: "sheets",
    title: "Google Sheets",
    category: "accounting",
    desc: "Appends formula-safe rows into your 'AuditFlow Ledger' sheet via Sheets API v4.",
    isOAuth: true,
    oauthProvider: "sheets",
    composioProvider: "sheets",
  },
  {
    key: "excel",
    backendType: "excel",
    brand: "excel",
    title: "Excel Workbook",
    category: "accounting",
    desc: "Appends formula-safe rows keyed by invoice reference with Windows file-lock protection.",
  },
  {
    key: "word",
    backendType: "word",
    brand: "word",
    title: "Word Export Reports",
    category: "communication",
    desc: "Generates summary .docx reports with KPI tables, per-currency totals, and review audits.",
  },
  {
    key: "xero",
    backendType: "xero",
    brand: "xero",
    title: "Xero Accounting",
    category: "accounting",
    desc: "Creates DRAFT bills (ACCPAY) and verifies totals. Granular 2026 OAuth scopes.",
    isOAuth: true,
    oauthProvider: "xero",
    composioProvider: "xero",
  },
  {
    key: "quickbooks",
    backendType: "quickbooks",
    brand: "quickbooks",
    title: "QuickBooks Online",
    category: "accounting",
    desc: "Finds/creates suppliers, checks duplicate bills, and verifies draft totals.",
    isOAuth: true,
    oauthProvider: "quickbooks",
    composioProvider: "quickbooks",
  },
  {
    key: "ms_outlook",
    backendType: "outlook",
    brand: "outlook",
    title: "Microsoft Outlook",
    category: "email",
    desc: "Ingests invoice attachments received in your Outlook inbox. Read-only.",
    isOAuth: true,
    oauthProvider: "outlook",
    composioProvider: "outlook",
    canSync: true,
    syncSource: "outlook",
  },
  {
    key: "ms_onedrive",
    backendType: "onedrive",
    brand: "onedrive",
    title: "Microsoft OneDrive",
    category: "storage",
    desc: "Syncs invoice PDFs, spreadsheets, and images from your OneDrive audit folders.",
    isOAuth: true,
    oauthProvider: "onedrive",
    composioProvider: "onedrive",
    canSync: true,
    syncSource: "onedrive",
  },
  {
    key: "ms_sharepoint",
    backendType: "microsoft",
    brand: "sharepoint",
    title: "Microsoft SharePoint",
    category: "storage",
    desc: "Pulls invoice documents from company SharePoint document libraries.",
    isOAuth: true,
    oauthProvider: "microsoft",
    canSync: true,
    syncSource: "sharepoint",
  },
  {
    key: "dropbox",
    backendType: "dropbox",
    brand: "dropbox",
    title: "Dropbox",
    category: "storage",
    desc: "Syncs invoice PDFs and spreadsheets from your designated company Dropbox folder.",
    isOAuth: true,
    oauthProvider: "dropbox",
    composioProvider: "dropbox",
    canSync: true,
    syncSource: "dropbox",
  },
  {
    key: "gmail",
    backendType: "gmail",
    brand: "gmail",
    title: "Gmail",
    category: "email",
    desc: "Pull invoice attachments directly from Gmail via Composio Managed Auth.",
    isOAuth: true,
    oauthProvider: "gmail",
    composioProvider: "gmail",
    canSync: true,
    syncSource: "gmail",
  },
  {
    key: "google_drive",
    backendType: "google_drive",
    brand: "google_drive",
    title: "Google Drive",
    category: "storage",
    desc: "Sync invoice PDFs from your Google Drive audit folders and archive approved bills.",
    isOAuth: true,
    oauthProvider: "google_drive",
    composioProvider: "google_drive",
    canSync: true,
    syncSource: "google_drive",
  },
  {
    key: "box",
    backendType: "box",
    brand: "box",
    title: "Box",
    category: "storage",
    desc: "Connect Box enterprise folders to ingest vendor invoices automatically.",
    isOAuth: true,
    oauthProvider: "box",
    composioProvider: "box",
    canSync: true,
    syncSource: "box",
  },
  {
    key: "zoho_books",
    backendType: "zoho_books",
    brand: "zoho_books",
    title: "Zoho Books",
    category: "accounting",
    desc: "Create approved bills through Composio and verify the resulting total.",
    isOAuth: true,
    oauthProvider: "zoho_books",
    composioProvider: "zoho_books",
  },
  {
    key: "freshbooks",
    backendType: "freshbooks",
    brand: "freshbooks",
    title: "FreshBooks",
    category: "accounting",
    desc: "Create FreshBooks expenses or unpaid bills from approved invoices.",
    isOAuth: true,
    oauthProvider: "freshbooks",
    composioProvider: "freshbooks",
  },
  {
    key: "teams",
    backendType: "teams",
    brand: "teams",
    title: "Microsoft Teams",
    category: "communication",
    desc: "Send invoice review alerts and approval summaries to finance Teams channels.",
    isOAuth: true,
    oauthProvider: "teams",
    composioProvider: "teams",
  },
  {
    key: "notion",
    backendType: "notion",
    brand: "notion",
    title: "Notion",
    category: "communication",
    desc: "Log verified invoice summaries and audit notes into your Notion workspace.",
    isOAuth: true,
    oauthProvider: "notion",
    composioProvider: "notion",
  },
  {
    key: "airtable",
    backendType: "airtable",
    brand: "airtable",
    title: "Airtable",
    category: "accounting",
    desc: "Sync extracted invoice line items and approval statuses to Airtable bases.",
    isOAuth: true,
    oauthProvider: "airtable",
    composioProvider: "airtable",
  },
  {
    key: "zoho_mail",
    backendType: "zoho_mail",
    brand: "zoho",
    title: "Zoho Mail",
    category: "email",
    desc: "Connect Zoho Mail through Composio Managed Auth for invoice attachment ingestion.",
    isOAuth: true,
    oauthProvider: "zoho_mail",
    composioProvider: "zoho_mail",
    canSync: true,
    syncSource: "zoho_mail",
  },
];

const CONNECTOR_TARGET_FIELDS: Partial<
  Record<ConnectorType, Array<{ key: string; label: string }>>
> = {
  slack: [{ key: "channel_id", label: "Slack channel ID" }],
  teams: [
    { key: "team_id", label: "Teams team ID" },
    { key: "channel_id", label: "Teams channel ID" },
  ],
  notion: [{ key: "parent_page_id", label: "Notion parent page ID" }],
  airtable: [
    { key: "base_id", label: "Airtable base ID" },
    { key: "table_id", label: "Airtable table ID" },
  ],
  google_drive: [{ key: "folder_id", label: "Drive folder ID (optional)" }],
  box: [{ key: "folder_id", label: "Box folder ID (optional; default: root)" }],
  onedrive: [{ key: "folder_path", label: "OneDrive folder path (optional)" }],
  zoho_mail: [
    { key: "account_id", label: "Zoho Mail account ID (optional if one account)" },
    { key: "folder_id", label: "Zoho Mail folder ID (optional; default: Inbox)" },
    { key: "api_domain", label: "Zoho Mail API host (optional; default: mail.zoho.com)" },
  ],
  zoho_books: [
    { key: "organization_id", label: "Zoho Books organization ID" },
    { key: "account_id", label: "Zoho Books expense account ID" },
    { key: "api_domain", label: "Zoho Books API host (optional; default: www.zohoapis.com)" },
  ],
  freshbooks: [
    { key: "account_id", label: "FreshBooks account ID" },
    { key: "category_id", label: "FreshBooks expense category ID" },
    { key: "document_type", label: "FreshBooks document type: bill or expense (default: bill)" },
  ],
};

export function Settings({ user }: SettingsProps) {
  const queryClient = useQueryClient();
  const [tab, setTab] = useState<SettingsTab>("team");

  // Team creation state
  const [newName, setNewName] = useState("");
  const [newEmail, setNewEmail] = useState("");
  const [newPassword, setNewPassword] = useState("");
  const [newRole, setNewRole] = useState<Role>("uploader");
  const [teamBusy, setTeamBusy] = useState(false);
  const {
    message: teamFeedback,
    show: showTeamFeedback,
    clear: clearTeamFeedback,
  } = useAutoDismiss<{ type: "success" | "error"; text: string }>();

  // Connector UI feedback & action states
  const {
    message: connFeedback,
    show: showConnFeedback,
    clear: clearConnFeedback,
  } = useAutoDismiss<{ type: "success" | "error"; text: string }>();
  const [busyCardKey, setBusyCardKey] = useState<string | null>(null);
  const [retryingLogId, setRetryingLogId] = useState<string | null>(null);
  const [copiedKey, setCopiedKey] = useState<string | null>(null);
  const [targetInputs, setTargetInputs] = useState<
    Record<string, Record<string, string>>
  >({});

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: fetchUsers,
  });

  const connectorsQuery = useQuery({
    queryKey: ["company-connectors"],
    queryFn: fetchConnectors,
  });

  const composioStatusQuery = useQuery({
    queryKey: ["composio-status"],
    queryFn: fetchComposioStatus,
    enabled: tab === "plugins",
  });

  const connectorLogsQuery = useQuery({
    queryKey: ["connector-logs"],
    queryFn: () => fetchConnectorLogs({ limit: 30 }),
    enabled: tab === "plugins",
  });

  const [workspaceFilter, setWorkspaceFilter] = useState<
    "all" | "registered" | "sandbox" | "creator"
  >("all");

  const creatorQuery = useQuery({
    queryKey: ["creator-overview"],
    queryFn: fetchCreatorOverview,
    enabled: Boolean(user.is_creator) && tab === "creator",
  });

  // Listen for popup callback message
  useEffect(() => {
    const handlePopupMessage = (evt: MessageEvent) => {
      const data = evt.data;
      if (data && typeof data === "object" && data.type === "connector_connected") {
        void queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
        void queryClient.invalidateQueries({ queryKey: ["connector-logs"] });
        showConnFeedback({
          type: "success",
          text: `${String(data.provider || "Connector").toUpperCase()} connected successfully!`,
        });
      } else if (data && typeof data === "object" && data.type === "connector_error") {
        showConnFeedback({
          type: "error",
          text: String(data.message || "Connection was cancelled or failed."),
        });
      }
    };
    window.addEventListener("message", handlePopupMessage);
    return () => window.removeEventListener("message", handlePopupMessage);
  }, [queryClient, showConnFeedback]);

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setTeamBusy(true);
    clearTeamFeedback();
    try {
      const created = await createTeamUser({
        name: newName.trim(),
        email: newEmail.trim(),
        password: newPassword,
        role: newRole,
      });
      setNewName("");
      setNewEmail("");
      setNewPassword("");
      setNewRole("uploader");
      await queryClient.invalidateQueries({ queryKey: ["admin-users"] });
      showTeamFeedback({
        type: "success",
        text: `Created ${created.role} account for ${created.email}.`,
      });
    } catch (err) {
      showTeamFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not create user.",
      });
    } finally {
      setTeamBusy(false);
    }
  };

  const handleToggleUser = async (
    targetId: string,
    payload: { role?: Role; is_active?: boolean }
  ) => {
    clearTeamFeedback();
    try {
      await updateTeamUser(targetId, payload);
      await queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    } catch (err) {
      showTeamFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not update user.",
      });
    }
  };

  const byType: Record<string, ConnectorInfo> = {};
  for (const c of connectorsQuery.data || []) {
    byType[c.connector_type] = c;
  }

  const handleConnectOAuth = async (item: IntegrationDisplayItem) => {
    if (!item.oauthProvider) return;
    setBusyCardKey(item.key);
    clearConnFeedback();
    try {
      if (
        item.composioProvider &&
        composioStatusQuery.data?.providers?.[item.composioProvider] === false
      ) {
        throw new Error(
          `Composio is not configured for ${item.title}. Check the server Auth Config ID.`
        );
      }
      const useComposio = Boolean(item.composioProvider);
      const res = await startConnectorOAuth(item.oauthProvider, useComposio);
      const popup = window.open(
        res.authorize_url,
        "auditflow_oauth",
        "width=600,height=720,menubar=no,toolbar=no,status=no"
      );
      if (!popup || popup.closed) {
        showConnFeedback({
          type: "error",
          text: "Popup blocked by your browser. Please allow popups for this site.",
        });
      } else {
        showConnFeedback({
          type: "success",
          text: `Authorization opened for ${item.title}. Complete sign-in in the popup window.`,
        });
      }
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not start authorization.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleEnableBuiltin = async (ctype: ConnectorType, itemKey: string) => {
    setBusyCardKey(itemKey);
    clearConnFeedback();
    try {
      await updateConnector(ctype, { enabled: true, config: {} });
      await queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
      showConnFeedback({
        type: "success",
        text: `${ctype.toUpperCase()} integration enabled.`,
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not enable integration.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleSaveTargetSettings = async (item: IntegrationDisplayItem) => {
    const fields = CONNECTOR_TARGET_FIELDS[item.backendType] || [];
    if (fields.length === 0) return;
    setBusyCardKey(item.key);
    clearConnFeedback();
    try {
      const current = byType[item.backendType];
      const config = { ...(current?.config || {}) };
      for (const field of fields) {
        config[field.key] =
          targetInputs[item.key]?.[field.key] ??
          String(config[field.key] ?? "");
      }
      await updateConnector(item.backendType, {
        enabled: Boolean(current?.enabled),
        config,
      });
      await queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
      showConnFeedback({
        type: "success",
        text: `${item.title} destination settings saved.`,
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text:
          err instanceof Error
            ? err.message
            : `Could not save ${item.title} settings.`,
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleDisconnect = async (ctype: ConnectorType, itemKey: string) => {
    setBusyCardKey(itemKey);
    clearConnFeedback();
    try {
      await disconnectConnector(ctype);
      await queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
      showConnFeedback({
        type: "success",
        text: `Disconnected ${ctype.toUpperCase()} and cleared credentials.`,
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Disconnect failed.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleTest = async (ctype: ConnectorType, itemKey: string) => {
    setBusyCardKey(itemKey);
    clearConnFeedback();
    try {
      const res = await testConnector(ctype, true);
      showConnFeedback({
        type: res.ok ? "success" : "error",
        text: res.message,
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Test failed.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleSync = async (item: IntegrationDisplayItem) => {
    setBusyCardKey(item.key);
    clearConnFeedback();
    try {
      const provider =
        item.syncSource === "sharepoint"
          ? "microsoft"
          : item.syncSource;
      if (!provider) {
        throw new Error(`Sync is not configured for ${item.title}.`);
      }
      const source = item.syncSource === "sharepoint" ? "sharepoint" : "all";
      const res = await syncConnector(provider, source);
      if (res.ok) {
        showConnFeedback({
          type: "success",
          text: `Sync complete: ${res.queued_count ?? 0} invoices queued, ${res.skipped_count ?? 0} skipped.`,
        });
        await queryClient.invalidateQueries({ queryKey: ["review-queue"] });
      } else {
        showConnFeedback({
          type: "error",
          text: res.message || res.errors?.join("; ") || "Sync encountered an error.",
        });
      }
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Sync request failed.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleActivateEmail = async (itemKey: string, regenerate = false) => {
    setBusyCardKey(itemKey);
    clearConnFeedback();
    try {
      const res = await activateInboundEmail(regenerate);
      await queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
      const addr = String(res.config?.inbound_address || "");
      showConnFeedback({
        type: "success",
        text: regenerate
          ? `Generated new forwarding address: ${addr}`
          : `Activated forwarding address: ${addr}`,
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not activate email address.",
      });
    } finally {
      setBusyCardKey(null);
    }
  };

  const handleCopy = (text: string, itemKey: string) => {
    void navigator.clipboard.writeText(text);
    setCopiedKey(itemKey);
    setTimeout(() => setCopiedKey(null), 2000);
  };

  const handleRetryLog = async (logId: string) => {
    setRetryingLogId(logId);
    clearConnFeedback();
    try {
      const res = await retryConnectorLogEntry(logId);
      await queryClient.invalidateQueries({ queryKey: ["connector-logs"] });
      showConnFeedback({
        type: res.ok ? "success" : "error",
        text: res.ok
          ? `Retried ${res.connector_name || "connector"} (${res.status}).`
          : res.error_message || "Retry failed.",
      });
    } catch (err) {
      showConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Retry failed.",
      });
    } finally {
      setRetryingLogId(null);
    }
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Workspace Settings
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Manage team roles, 1-click accounting &amp; cloud integrations, and verification controls.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-[#1E3352]">
        {(
          [
            { key: "team", label: "Team & Roles", Icon: Users },
            { key: "plugins", label: "Integrations & Delivery", Icon: Plug },
            { key: "system", label: "Controls & Limits", Icon: Shield },
            ...(user.is_creator
              ? [{ key: "creator" as const, label: "Workspaces", Icon: Crown }]
              : []),
          ] as const
        ).map(({ key, label, Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => setTab(key)}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
              tab === key
                ? "border-[#0F766E] text-[#0F766E] dark:border-[#14B8A6] dark:text-[#14B8A6]"
                : "border-transparent text-slate-500 hover:text-slate-800 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <Icon className="h-4 w-4" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* TAB 1: TEAM & ROLES */}
      {tab === "team" && (
        <div className="grid gap-6 lg:grid-cols-12">
          <form
            onSubmit={handleCreateUser}
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E] lg:col-span-5"
          >
            <div className="flex items-center gap-2">
              <UserPlus className="h-5 w-5 text-blue-700 dark:text-blue-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Add Team Member
              </h2>
            </div>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Assign Admin, Reviewer, or Uploader permissions inside your workspace.
            </p>

            {teamFeedback && (
              <div
                className={`flex items-start gap-2 rounded-lg border p-3 text-xs font-medium ${
                  teamFeedback.type === "success"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300"
                    : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
                }`}
              >
                {teamFeedback.type === "success" ? (
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                ) : (
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                )}
                <span>{teamFeedback.text}</span>
              </div>
            )}

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Full Name
              </label>
              <input
                type="text"
                required
                minLength={2}
                value={newName}
                onChange={(e) => setNewName(e.target.value)}
                placeholder="e.g. Daniel Mensah"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-700 focus:outline-none dark:border-[#1E3352] dark:bg-[#071324] dark:text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Work Email
              </label>
              <input
                type="email"
                required
                value={newEmail}
                onChange={(e) => setNewEmail(e.target.value)}
                placeholder="staff@company.com"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-700 focus:outline-none dark:border-[#1E3352] dark:bg-[#071324] dark:text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Password (min 8 chars)
              </label>
              <input
                type="password"
                required
                minLength={8}
                value={newPassword}
                onChange={(e) => setNewPassword(e.target.value)}
                placeholder="••••••••"
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-700 focus:outline-none dark:border-[#1E3352] dark:bg-[#071324] dark:text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Assigned Role
              </label>
              <select
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as Role)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-blue-700 focus:outline-none dark:border-[#1E3352] dark:bg-[#071324] dark:text-white"
              >
                <option value="uploader">Uploader — Upload &amp; track own files</option>
                <option value="reviewer">Reviewer — Review all uploads &amp; approve</option>
                <option value="admin">Admin — Full control, audit &amp; integrations</option>
              </select>
            </div>

            <button
              type="submit"
              disabled={teamBusy}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
            >
              {teamBusy && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>Create Account</span>
            </button>
          </form>

          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E] lg:col-span-7">
            <div className="border-b border-slate-200 px-5 py-4 dark:border-[#1E3352]">
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Workspace Members
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-[#1E3352] dark:bg-[#071324]/60 dark:text-slate-400">
                  <tr>
                    <th className="px-4 py-3 font-semibold">Member</th>
                    <th className="px-4 py-3 font-semibold">Role</th>
                    <th className="px-4 py-3 font-semibold">Status</th>
                    <th className="px-4 py-3 text-right font-semibold">Manage</th>
                  </tr>
                </thead>
                <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                  {(usersQuery.data || []).map((u) => (
                    <tr key={u.id}>
                      <td className="px-4 py-3">
                        <div className="font-medium text-slate-900 dark:text-white">
                          {u.name}
                        </div>
                        <div className="text-xs text-slate-500">{u.email}</div>
                      </td>
                      <td className="px-4 py-3">
                        {u.is_creator || u.id === user.id ? (
                          <span className="rounded-md border border-blue-200 bg-blue-50 px-2 py-0.5 text-xs font-semibold uppercase text-blue-800 dark:border-blue-900 dark:bg-blue-950/60 dark:text-blue-300">
                            {u.role}
                          </span>
                        ) : (
                          <select
                            aria-label={`Role for ${u.email}`}
                            value={u.role}
                            onChange={(e) =>
                              handleToggleUser(u.id, { role: e.target.value as Role })
                            }
                            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-800 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-200"
                          >
                            <option value="uploader">Uploader</option>
                            <option value="reviewer">Reviewer</option>
                            <option value="admin">Admin</option>
                          </select>
                        )}
                      </td>
                      <td className="px-4 py-3">
                        <span
                          className={`inline-flex items-center rounded-full px-2 py-0.5 text-xs font-medium ${
                            u.is_active
                              ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                              : "bg-slate-200 text-slate-700 dark:bg-slate-800 dark:text-slate-400"
                          }`}
                        >
                          {u.is_active ? "Active" : "Disabled"}
                        </span>
                      </td>
                      <td className="px-4 py-3 text-right">
                        {!u.is_creator && u.id !== user.id && (
                          <button
                            type="button"
                            onClick={() =>
                              handleToggleUser(u.id, { is_active: !u.is_active })
                            }
                            className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800"
                          >
                            {u.is_active ? "Disable" : "Enable"}
                          </button>
                        )}
                      </td>
                    </tr>
                  ))}
                </tbody>
              </table>
            </div>
          </div>
        </div>
      )}

      {/* TAB 2: INTEGRATIONS & DELIVERY LOGS (13 1-CLICK CARDS) */}
      {tab === "plugins" && (
        <div className="space-y-6">
          {connFeedback && (
            <div
              className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm font-medium ${
                connFeedback.type === "success"
                  ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900/60 dark:bg-emerald-950/40 dark:text-emerald-300"
                  : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
              }`}
            >
              {connFeedback.type === "success" ? (
                <CheckCircle2 className="h-4 w-4 shrink-0" />
              ) : (
                <AlertCircle className="h-4 w-4 shrink-0" />
              )}
              <span>{connFeedback.text}</span>
            </div>
          )}

          <div className="flex items-center justify-between">
            <div>
              <h2 className="text-base font-bold text-slate-900 dark:text-white">
                Connected Apps &amp; Ingestion Sources
              </h2>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                1-click OAuth, cloud sync, and dedicated email forwarding. All credentials encrypted at rest.
              </p>
            </div>
            <button
              type="button"
              onClick={() => {
                void connectorsQuery.refetch();
                void connectorLogsQuery.refetch();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${
                  connectorsQuery.isFetching || connectorLogsQuery.isFetching
                    ? "animate-spin"
                    : ""
                }`}
              />
              <span>Refresh</span>
            </button>
          </div>

          <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-3">
            {INTEGRATIONS_CATALOG.map((item) => {
              const backendConn = byType[item.backendType];
              const isEnabled = Boolean(backendConn?.enabled);
              const cfg = backendConn?.config || {};
              const isBusy = busyCardKey === item.key;

              // Display details per connector
              const statusPill = isEnabled ? "Connected" : "Not linked";
              let connectionDetail: string | null = null;

              if (item.backendType === "xero" && cfg.tenant_name) {
                connectionDetail = `Org: ${String(cfg.tenant_name)}`;
              } else if (item.backendType === "quickbooks" && cfg.realm_id) {
                connectionDetail = `Realm: ${String(cfg.realm_id)}`;
              } else if (item.backendType === "slack" && cfg.channel) {
                connectionDetail = `Channel: ${String(cfg.channel)}`;
              } else if (item.backendType === "microsoft" && cfg.account_email) {
                connectionDetail = `Account: ${String(cfg.account_email)}`;
              } else if (item.backendType === "dropbox" && cfg.account_email) {
                connectionDetail = `Account: ${String(cfg.account_email)}`;
              } else if (item.backendType === "inbound_email" && cfg.inbound_address) {
                connectionDetail = String(cfg.inbound_address);
              } else if (cfg.auth_method === "composio") {
                connectionDetail = "Connected via Composio";
              }

              return (
                <div
                  key={item.key}
                  className="flex flex-col justify-between rounded-xl border border-slate-200 bg-white p-5 shadow-xs transition hover:border-slate-300 dark:border-[#1E3352] dark:bg-[#0B192E] dark:hover:border-slate-700"
                >
                  <div>
                    <div className="flex items-start justify-between gap-3">
                      <ConnectorLogo brand={item.brand} />
                      <span
                        className={`inline-flex shrink-0 items-center gap-1 rounded-md px-2 py-0.5 text-[11px] font-semibold ${
                          isEnabled
                            ? "border border-emerald-200 bg-emerald-50 text-[#15803D] dark:border-emerald-500/30 dark:bg-[#15803D]/20 dark:text-emerald-300"
                            : "border border-slate-200 bg-slate-50 text-slate-500 dark:border-[#1E3352] dark:bg-[#081426] dark:text-slate-400"
                        }`}
                      >
                        {isEnabled && <CheckCircle2 className="h-3 w-3" />}
                        <span>{statusPill}</span>
                      </span>
                    </div>

                    <h3 className="mt-3.5 text-sm font-bold text-slate-900 dark:text-white">
                      {item.title}
                    </h3>
                    <p className="mt-1 text-xs leading-relaxed text-slate-500 dark:text-slate-400">
                      {item.desc}
                    </p>

                    {connectionDetail && (
                      <div className="mt-2 text-[11px] font-medium text-blue-800 dark:text-blue-300">
                        {connectionDetail}
                      </div>
                    )}

                    {(CONNECTOR_TARGET_FIELDS[item.backendType] || []).length >
                      0 && (
                      <div className="mt-3 space-y-2 rounded-lg border border-slate-200 bg-slate-50 p-3 dark:border-[#1E3352] dark:bg-[#071324]">
                        {(CONNECTOR_TARGET_FIELDS[item.backendType] || []).map(
                          (field) => (
                            <label
                              key={field.key}
                              className="block text-[11px] font-medium text-slate-600 dark:text-slate-300"
                            >
                              {field.label}
                              <input
                                type="text"
                                value={
                                  targetInputs[item.key]?.[field.key] ??
                                  String(cfg[field.key] ?? "")
                                }
                                onChange={(event) =>
                                  setTargetInputs((current) => ({
                                    ...current,
                                    [item.key]: {
                                      ...current[item.key],
                                      [field.key]: event.target.value,
                                    },
                                  }))
                                }
                                className="mt-1 w-full rounded-md border border-slate-300 bg-white px-2 py-1.5 text-xs text-slate-900 focus:border-blue-500 focus:outline-none dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-100"
                              />
                            </label>
                          )
                        )}
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleSaveTargetSettings(item)}
                          className="rounded-md border border-slate-300 bg-white px-2.5 py-1.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-[#1E3352] dark:bg-[#10223D] dark:text-slate-200"
                        >
                          Save destination settings
                        </button>
                      </div>
                    )}

                    {/* Email Forwarding helper box */}
                    {item.isEmailForwarding && isEnabled && Boolean(cfg.inbound_address) && (
                      <div className="mt-3 rounded-lg border border-slate-200 bg-slate-50 p-2.5 text-xs dark:border-[#1E3352] dark:bg-[#071324]">
                        <div className="text-[10px] font-bold uppercase tracking-wider text-slate-500">
                          Forwarding Address
                        </div>
                        <div className="mt-1 flex items-center justify-between gap-2">
                          <code className="truncate font-mono text-[11px] text-slate-800 dark:text-slate-200">
                            {String(cfg.inbound_address)}
                          </code>
                          <button
                            type="button"
                            onClick={() =>
                              handleCopy(String(cfg.inbound_address), item.key)
                            }
                            className="inline-flex items-center gap-1 rounded border border-slate-300 bg-white px-2 py-0.5 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300"
                          >
                            {copiedKey === item.key ? (
                              <Check className="h-3 w-3 text-emerald-600" />
                            ) : (
                              <Copy className="h-3 w-3" />
                            )}
                            <span>{copiedKey === item.key ? "Copied" : "Copy"}</span>
                          </button>
                        </div>
                        <p className="mt-1.5 text-[10px] text-slate-500">
                          Add a free auto-forward rule in {item.emailProvider} to push bills straight to Inbox.
                        </p>
                      </div>
                    )}
                  </div>

                  {/* Actions Bar */}
                  <div className="mt-4 flex flex-wrap items-center gap-2 border-t border-slate-100 pt-3 dark:border-[#1E3352]/80">
                    {!isEnabled ? (
                      item.isOAuth ? (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleConnectOAuth(item)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
                        >
                          {isBusy ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <ExternalLink className="h-3.5 w-3.5" />
                          )}
                          <span>Connect</span>
                        </button>
                      ) : item.isEmailForwarding ? (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleActivateEmail(item.key)}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
                        >
                          {isBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          <span>Activate Address</span>
                        </button>
                      ) : (
                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleEnableBuiltin(item.backendType, item.key)}
                          className="rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
                        >
                          {isBusy && <Loader2 className="h-3.5 w-3.5 animate-spin" />}
                          <span>Enable</span>
                        </button>
                      )
                    ) : (
                      <>
                        {item.canSync && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleSync(item)}
                            className="inline-flex items-center gap-1 rounded-lg border border-blue-300 bg-blue-50 px-2.5 py-1.5 text-xs font-semibold text-blue-800 hover:bg-blue-100 disabled:opacity-50 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-300"
                          >
                            {isBusy ? (
                              <Loader2 className="h-3 w-3 animate-spin" />
                            ) : (
                              <RefreshCw className="h-3 w-3" />
                            )}
                            <span>Sync Now</span>
                          </button>
                        )}

                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleTest(item.backendType, item.key)}
                          className="rounded-lg border border-slate-300 px-2.5 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800"
                        >
                          Test
                        </button>

                        {item.isEmailForwarding && (
                          <button
                            type="button"
                            disabled={isBusy}
                            onClick={() => handleActivateEmail(item.key, true)}
                            className="rounded-lg border border-slate-300 px-2 py-1.5 text-[11px] font-medium text-slate-600 hover:bg-slate-50 disabled:opacity-50 dark:border-[#1E3352] dark:text-slate-300"
                          >
                            Regenerate
                          </button>
                        )}

                        <button
                          type="button"
                          disabled={isBusy}
                          onClick={() => handleDisconnect(item.backendType, item.key)}
                          className="inline-flex items-center gap-1 rounded-lg border border-rose-200 px-2 py-1.5 text-[11px] font-semibold text-rose-700 hover:bg-rose-50 disabled:opacity-50 dark:border-rose-900/60 dark:text-rose-400 dark:hover:bg-rose-950/40"
                        >
                          <Trash2 className="h-3 w-3" />
                          <span>Disconnect</span>
                        </button>
                      </>
                    )}
                  </div>
                </div>
              );
            })}
          </div>

          {/* Delivery Log Section */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-[#1E3352]">
              <div>
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Delivery Log
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Every delivery attempt across accounting, communication, and spreadsheet targets.
                </p>
              </div>
              <span className="text-xs tabular-nums text-slate-500">
                {connectorLogsQuery.data?.total ?? 0} total
              </span>
            </div>

            {(connectorLogsQuery.data?.items || []).length === 0 ? (
              <div className="px-5 py-8 text-center text-xs text-slate-500 dark:text-slate-400">
                No deliveries recorded yet. Approve an invoice or push to accounting to view logs here.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500 dark:border-[#1E3352] dark:bg-[#071324]/60 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Integration</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Attempt</th>
                      <th className="px-4 py-2.5 font-semibold">Details / Error</th>
                      <th className="px-4 py-2.5 font-semibold">When</th>
                      <th className="px-4 py-2.5 text-right font-semibold">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-[#1E3352]">
                    {(connectorLogsQuery.data?.items || []).map((log) => {
                      const needsAttn = Boolean(
                        log.response_payload?.needs_attention
                      );
                      return (
                        <tr key={log.id} className="hover:bg-slate-50/70 dark:hover:bg-[#10223D]/40">
                          <td className="px-4 py-2.5 font-semibold text-slate-900 dark:text-white">
                            {log.connector_name}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={`inline-flex items-center gap-1 rounded-md border px-2 py-0.5 text-[11px] font-semibold ${
                                log.status === "success"
                                  ? "border-emerald-200 bg-emerald-50 text-[#15803D] dark:border-emerald-500/30 dark:bg-[#15803D]/20 dark:text-emerald-300"
                                  : log.status === "retrying"
                                    ? "border-amber-200 bg-amber-50 text-[#B45309] dark:border-amber-500/30 dark:bg-[#B45309]/20 dark:text-amber-300"
                                    : "border-red-200 bg-red-50 text-[#DC2626] dark:border-red-500/30 dark:bg-[#DC2626]/20 dark:text-red-300"
                              }`}
                            >
                              {log.status === "success" ? (
                                <CheckCircle2 className="h-3 w-3" />
                              ) : (
                                <AlertCircle className="h-3 w-3" />
                              )}
                              <span>{log.status}</span>
                            </span>
                            {needsAttn && (
                              <span className="ml-1.5 inline-flex items-center rounded-md border border-amber-200 bg-amber-50 px-2 py-0.5 text-[11px] font-semibold text-[#B45309] dark:border-amber-500/30 dark:bg-[#B45309]/20 dark:text-amber-300">
                                Needs attention
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 font-mono tabular-nums text-slate-600 dark:text-slate-400">
                            # {log.attempt}
                          </td>
                          <td className="max-w-xs truncate px-4 py-2.5 font-mono text-[11px] text-slate-600 dark:text-slate-300">
                            {log.error_message ||
                              (log.response_payload?.external_id
                                ? `External ID: ${String(log.response_payload.external_id)}`
                                : "Delivered")}
                          </td>
                          <td className="px-4 py-2.5 tabular-nums text-slate-500 dark:text-slate-400">
                            {new Date(log.created_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {log.status === "failed" && log.record_id && (
                              <button
                                type="button"
                                disabled={retryingLogId === log.id}
                                onClick={() => handleRetryLog(log.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-[#1E3352] dark:text-slate-200 dark:hover:bg-slate-800"
                              >
                                <RotateCw
                                  className={`h-3 w-3 ${
                                    retryingLogId === log.id ? "animate-spin" : ""
                                  }`}
                                />
                                <span>Retry</span>
                              </button>
                            )}
                          </td>
                        </tr>
                      );
                    })}
                  </tbody>
                </table>
              </div>
            )}
          </div>
        </div>
      )}

      {/* TAB 3: CONTROLS & LIMITS */}
      {tab === "system" && (
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
            <div className="flex items-center gap-2">
              <Cpu className="h-5 w-5 text-blue-700 dark:text-blue-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Verification Engines
              </h2>
            </div>
            <dl className="mt-4 space-y-2.5 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Primary Reader</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  gemini-3.5-flash-lite (Vision)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Independent Cross-Check</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  openai/gpt-oss-120b
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Rule Verification</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  R1–R15 Deterministic Checks
                </dd>
              </div>
            </dl>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
            <div className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-amber-600 dark:text-amber-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Safety &amp; Usage Limits
              </h2>
            </div>
            <dl className="mt-4 space-y-2.5 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Max File Size &amp; Pages</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  25 MB per file (up to 100 PDF pages)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Workspace Plan</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  {user.usage?.is_unrestricted
                    ? "Unlimited"
                    : `Standard (${user.usage?.usage_count ?? 0} / ${user.usage?.usage_limit ?? 3} upload actions)`}
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Lookup Tool Cap</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  5 calls / 30s timeout
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Max Modify Rounds</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  5 rounds before Admin escalation
                </dd>
              </div>
            </dl>
          </div>
        </div>
      )}

      {/* TAB 4: CREATOR WORKSPACES */}
      {tab === "creator" && user.is_creator && (
        <div className="space-y-5">
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-blue-200 bg-blue-50/70 px-4 py-3 text-xs text-blue-900 dark:border-blue-900/60 dark:bg-blue-950/30 dark:text-blue-200">
            <div className="flex items-center gap-2">
              <Crown className="h-4 w-4 shrink-0" />
              <span>
                Aggregate workspace telemetry only. Company invoices, documents,
                and chat messages stay strictly isolated from your workspace.
              </span>
            </div>
            <button
              type="button"
              onClick={() => void creatorQuery.refetch()}
              disabled={creatorQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-blue-300 bg-white px-2.5 py-1 text-xs font-semibold text-blue-800 hover:bg-blue-50 disabled:opacity-50 dark:border-blue-800 dark:bg-[#0B192E] dark:text-blue-300"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${creatorQuery.isFetching ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
          </div>

          {creatorQuery.isLoading && (
            <div className="flex items-center gap-2 text-sm text-slate-500">
              <Loader2 className="h-4 w-4 animate-spin" />
              <span>Loading workspace telemetry...</span>
            </div>
          )}

          {creatorQuery.isError && (
            <div className="rounded-xl border border-rose-200 bg-rose-50 p-4 text-sm text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/30 dark:text-rose-300">
              {creatorQuery.error instanceof Error
                ? creatorQuery.error.message
                : "Could not load workspace overview."}
            </div>
          )}

          {creatorQuery.data && (
            <>
              <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Registered Companies
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.registered_companies}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Guest Workspaces
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.sandbox_workspaces}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Total User Accounts
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.total_users}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Uploads / Chat Turns
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.total_uploads_used}
                    <span className="ml-2 text-xs font-normal text-slate-500">
                      ({creatorQuery.data.summary.total_records_count} recs ·{" "}
                      {creatorQuery.data.summary.total_chat_messages} msgs)
                    </span>
                  </div>
                </div>
              </div>

              <div className="flex flex-wrap gap-2">
                {(
                  [
                    { key: "all", label: "All" },
                    { key: "registered", label: "Registered" },
                    { key: "sandbox", label: "Guest" },
                    { key: "creator", label: "Primary" },
                  ] as const
                ).map((f) => (
                  <button
                    key={f.key}
                    type="button"
                    onClick={() => setWorkspaceFilter(f.key)}
                    className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                      workspaceFilter === f.key
                        ? "bg-blue-700 text-white dark:bg-blue-600"
                        : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-[#1E3352] dark:bg-[#071324]/60 dark:text-slate-400">
                      <tr>
                        <th className="px-4 py-3 font-semibold">Workspace</th>
                        <th className="px-4 py-3 font-semibold">Type</th>
                        <th className="px-4 py-3 font-semibold">Usage</th>
                        <th className="px-4 py-3 font-semibold">Counts</th>
                        <th className="px-4 py-3 font-semibold">Accounts</th>
                        <th className="px-4 py-3 font-semibold">Created</th>
                      </tr>
                    </thead>
                    <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                      {creatorQuery.data.workspaces
                        .filter(
                          (w) =>
                            workspaceFilter === "all" ||
                            w.workspace_type === workspaceFilter
                        )
                        .map((w) => (
                          <tr key={w.id} className="align-top">
                            <td className="px-4 py-3 font-medium text-slate-900 dark:text-white">
                              {w.name}
                            </td>
                            <td className="px-4 py-3">
                              <span
                                className={`inline-flex rounded-full px-2.5 py-0.5 text-xs font-semibold capitalize ${
                                  w.workspace_type === "creator"
                                    ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                                    : w.workspace_type === "sandbox"
                                      ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                                      : "bg-blue-100 text-blue-800 dark:bg-blue-950/60 dark:text-blue-300"
                                }`}
                              >
                                {w.workspace_type === "sandbox"
                                  ? "Guest"
                                  : w.workspace_type}
                              </span>
                            </td>
                            <td className="px-4 py-3 text-xs font-medium tabular-nums text-slate-700 dark:text-slate-300">
                              {w.usage_limit === null
                                ? `${w.usage_count} (Unlimited)`
                                : `${w.usage_count} / ${w.usage_limit}`}
                            </td>
                            <td className="px-4 py-3 text-xs tabular-nums text-slate-600 dark:text-slate-400">
                              <div>{w.record_count} records</div>
                              <div>
                                {w.chat_thread_count} threads ·{" "}
                                {w.chat_message_count} msgs
                              </div>
                            </td>
                            <td className="px-4 py-3 text-xs">
                              <div className="space-y-1">
                                {w.users.map((u) => (
                                  <div
                                    key={u.id}
                                    className="flex flex-wrap items-center gap-1.5"
                                  >
                                    <span className="font-medium text-slate-800 dark:text-slate-200">
                                      {u.email}
                                    </span>
                                    <span className="rounded bg-slate-100 px-1.5 py-0.5 text-[10px] font-semibold uppercase text-slate-600 dark:bg-slate-800 dark:text-slate-400">
                                      {u.role}
                                    </span>
                                  </div>
                                ))}
                              </div>
                            </td>
                            <td className="px-4 py-3 text-xs text-slate-500">
                              {new Date(w.created_at).toLocaleString()}
                            </td>
                          </tr>
                        ))}
                    </tbody>
                  </table>
                </div>
              </div>
            </>
          )}
        </div>
      )}
    </div>
  );
}