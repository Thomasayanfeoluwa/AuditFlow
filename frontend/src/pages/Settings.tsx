import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Cpu,
  Crown,
  ExternalLink,
  Loader2,
  Plug,
  RefreshCw,
  RotateCw,
  Shield,
  UserPlus,
  Users,
} from "lucide-react";
import {
  ConnectorInfo,
  createTeamUser,
  fetchConnectorLogs,
  fetchConnectors,
  fetchCreatorOverview,
  fetchUsers,
  retryConnectorLogEntry,
  Role,
  startXeroOAuth,
  testConnector,
  updateConnector,
  updateTeamUser,
  User,
} from "../api/client";

interface SettingsProps {
  user: User;
}

type SettingsTab = "team" | "plugins" | "system" | "creator";

const CONNECTOR_META: Record<
  ConnectorInfo["connector_type"],
  {
    title: string;
    desc: string;
    fields: Array<{ key: string; label: string; placeholder: string; secret?: boolean }>;
  }
> = {
  slack: {
    title: "Slack Notifications",
    desc: "Sends alerts when an invoice needs review, is saved, or fails delivery.",
    fields: [
      {
        key: "webhook_url",
        label: "Incoming Webhook URL",
        placeholder: "https://hooks.slack.com/services/...",
        secret: true,
      },
    ],
  },
  sheets: {
    title: "Google Sheets",
    desc: "Appends one clean row per approved invoice via Apps Script.",
    fields: [
      {
        key: "webhook_url",
        label: "Apps Script Web App URL",
        placeholder: "https://script.google.com/macros/s/.../exec",
        secret: true,
      },
      {
        key: "shared_token",
        label: "Shared Verification Token",
        placeholder: "Secret token checked inside Apps Script",
        secret: true,
      },
    ],
  },
  excel: {
    title: "Excel Workbook",
    desc: "Appends formula-safe rows keyed by invoice reference.",
    fields: [
      {
        key: "workbook_path",
        label: "Workbook File Path",
        placeholder: "output/invoices.xlsx",
      },
    ],
  },
  word: {
    title: "Word Export Reports",
    desc: "Generates summary .docx reports with KPI tables and reviewed items.",
    fields: [
      {
        key: "template_path",
        label: "Custom Template Path (Optional)",
        placeholder: "templates/monthly_report.docx",
      },
    ],
  },
  xero: {
    title: "Xero Accounting",
    desc: "Creates DRAFT bills (ACCPAY) and verifies totals. Auto-push is OFF by default.",
    fields: [
      {
        key: "client_id",
        label: "Xero OAuth Client ID",
        placeholder: "Your Xero app client ID",
      },
      {
        key: "client_secret",
        label: "Xero OAuth Client Secret",
        placeholder: "Your Xero app client secret",
        secret: true,
      },
      {
        key: "account_code",
        label: "Default Expense Account Code",
        placeholder: "e.g. 400",
      },
      {
        key: "tax_type",
        label: "Default Tax Type",
        placeholder: "e.g. INPUT2",
      },
    ],
  },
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
  const [teamFeedback, setTeamFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  // Connector editing state
  const [editingConnector, setEditingConnector] = useState<string | null>(null);
  const [connEnabled, setConnEnabled] = useState(false);
  const [connConfig, setConnConfig] = useState<Record<string, string>>({});
  const [xeroAutoPush, setXeroAutoPush] = useState(false);
  const [connFeedback, setConnFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);
  const [connBusy, setConnBusy] = useState(false);
  const [retryingLogId, setRetryingLogId] = useState<string | null>(null);

  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: fetchUsers,
  });

  const connectorsQuery = useQuery({
    queryKey: ["company-connectors"],
    queryFn: fetchConnectors,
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

  const handleCreateUser = async (e: React.FormEvent) => {
    e.preventDefault();
    setTeamBusy(true);
    setTeamFeedback(null);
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
      setTeamFeedback({
        type: "success",
        text: `Created ${created.role} account for ${created.email}.`,
      });
    } catch (err) {
      setTeamFeedback({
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
    setTeamFeedback(null);
    try {
      await updateTeamUser(targetId, payload);
      await queryClient.invalidateQueries({ queryKey: ["admin-users"] });
    } catch (err) {
      setTeamFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not update user.",
      });
    }
  };

  const openConnectorEditor = (c: ConnectorInfo) => {
    setEditingConnector(c.connector_type);
    setConnEnabled(c.enabled);
    const initial: Record<string, string> = {};
    for (const [k, v] of Object.entries(c.config || {})) {
      if (k === "auto_push") continue;
      initial[k] = typeof v === "string" ? v : String(v ?? "");
    }
    setXeroAutoPush(Boolean(c.config?.auto_push));
    setConnConfig(initial);
    setConnFeedback(null);
  };

  const handleSaveConnector = async (ctype: string) => {
    setConnBusy(true);
    setConnFeedback(null);
    try {
      const payloadConfig: Record<string, unknown> = { ...connConfig };
      if (ctype === "xero") {
        payloadConfig.auto_push = xeroAutoPush;
      }
      await updateConnector(ctype, { enabled: connEnabled, config: payloadConfig });
      await queryClient.invalidateQueries({ queryKey: ["company-connectors"] });
      setEditingConnector(null);
      setConnFeedback({
        type: "success",
        text: `${ctype.toUpperCase()} settings saved.`,
      });
    } catch (err) {
      setConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to save connector.",
      });
    } finally {
      setConnBusy(false);
    }
  };

  const handleTestConnector = async (ctype: string) => {
    setConnBusy(true);
    setConnFeedback(null);
    try {
      const res = await testConnector(ctype, true);
      setConnFeedback({
        type: res.ok ? "success" : "error",
        text: res.message,
      });
    } catch (err) {
      setConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Test failed.",
      });
    } finally {
      setConnBusy(false);
    }
  };

  const handleConnectXero = async () => {
    setConnBusy(true);
    setConnFeedback(null);
    try {
      const res = await startXeroOAuth();
      window.open(res.authorize_url, "_blank", "noopener,noreferrer");
      setConnFeedback({
        type: "success",
        text: "Xero authorization opened in a new tab. Approve your organization there, then click Refresh.",
      });
    } catch (err) {
      setConnFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not start Xero OAuth.",
      });
    } finally {
      setConnBusy(false);
    }
  };

  const handleRetryLog = async (logId: string) => {
    setRetryingLogId(logId);
    setConnFeedback(null);
    try {
      const res = await retryConnectorLogEntry(logId);
      await queryClient.invalidateQueries({ queryKey: ["connector-logs"] });
      setConnFeedback({
        type: res.ok ? "success" : "error",
        text: res.ok
          ? `Retried ${res.connector_name || "connector"} (${res.status}).`
          : res.error_message || "Retry failed.",
      });
    } catch (err) {
      setConnFeedback({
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
          Manage team roles, accounting integrations, and verification controls.
        </p>
      </div>

      {/* Tabs */}
      <div className="flex flex-wrap gap-1 border-b border-slate-200 dark:border-slate-800">
        {(
          [
            { key: "team", label: "Team & Roles", Icon: Users },
            { key: "plugins", label: "Integrations & Logs", Icon: Plug },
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
                ? "border-teal-700 text-teal-800 dark:border-teal-400 dark:text-teal-400"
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
            className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900 lg:col-span-5"
          >
            <div className="flex items-center gap-2">
              <UserPlus className="h-5 w-5 text-teal-700 dark:text-teal-400" />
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
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-700 focus:outline-none focus:ring-2 focus:ring-teal-700/15 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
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
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-700 focus:outline-none focus:ring-2 focus:ring-teal-700/15 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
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
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-700 focus:outline-none focus:ring-2 focus:ring-teal-700/15 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              />
            </div>

            <div>
              <label className="block text-xs font-semibold uppercase tracking-wide text-slate-500">
                Assigned Role
              </label>
              <select
                value={newRole}
                onChange={(e) => setNewRole(e.target.value as Role)}
                className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-teal-700 focus:outline-none focus:ring-2 focus:ring-teal-700/15 dark:border-slate-700 dark:bg-slate-950 dark:text-white"
              >
                <option value="uploader">Uploader — Upload &amp; track own files</option>
                <option value="reviewer">Reviewer — Review all uploads &amp; approve</option>
                <option value="admin">Admin — Full control, audit &amp; integrations</option>
              </select>
            </div>

            <button
              type="submit"
              disabled={teamBusy}
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-teal-700 px-4 py-2.5 text-sm font-semibold text-white hover:bg-teal-800 disabled:opacity-50 dark:bg-teal-600 dark:hover:bg-teal-500"
            >
              {teamBusy && <Loader2 className="h-4 w-4 animate-spin" />}
              <span>Create Account</span>
            </button>
          </form>

          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900 lg:col-span-7">
            <div className="border-b border-slate-200 px-5 py-4 dark:border-slate-800">
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Workspace Members
              </h2>
            </div>
            <div className="overflow-x-auto">
              <table className="w-full text-left text-sm">
                <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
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
                          <span className="rounded-md border border-teal-200 bg-teal-50 px-2 py-0.5 text-xs font-semibold uppercase text-teal-800 dark:border-teal-900 dark:bg-teal-950/60 dark:text-teal-300">
                            {u.role}
                          </span>
                        ) : (
                          <select
                            aria-label={`Role for ${u.email}`}
                            value={u.role}
                            onChange={(e) =>
                              handleToggleUser(u.id, { role: e.target.value as Role })
                            }
                            className="rounded-md border border-slate-300 bg-white px-2 py-1 text-xs font-medium text-slate-800 dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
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
                            className="rounded-md border border-slate-300 px-2.5 py-1 text-xs font-medium text-slate-700 hover:bg-slate-100 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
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

      {/* TAB 2: INTEGRATIONS & DELIVERY LOGS */}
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
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Accounting &amp; Team Integrations
            </h2>
            <button
              type="button"
              onClick={() => {
                void connectorsQuery.refetch();
                void connectorLogsQuery.refetch();
              }}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-300 dark:hover:bg-slate-800"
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

          <div className="grid gap-4 md:grid-cols-2">
            {(connectorsQuery.data || []).map((c) => {
              const meta = CONNECTOR_META[c.connector_type];
              const isEditing = editingConnector === c.connector_type;
              const xeroTenant =
                c.connector_type === "xero" && c.config?.tenant_id
                  ? String(c.config.tenant_name || c.config.tenant_id)
                  : null;

              return (
                <div
                  key={c.connector_type}
                  className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900"
                >
                  <div className="flex items-start justify-between gap-3">
                    <div>
                      <h3 className="text-sm font-bold text-slate-900 dark:text-white">
                        {meta.title}
                      </h3>
                      <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                        {meta.desc}
                      </p>
                      {xeroTenant && (
                        <p className="mt-1.5 text-xs font-medium text-emerald-700 dark:text-emerald-400">
                          Authorized org: {xeroTenant}
                        </p>
                      )}
                    </div>
                    <span
                      className={`inline-flex shrink-0 items-center gap-1 rounded-full px-2.5 py-0.5 text-xs font-medium ${
                        c.enabled
                          ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                          : "bg-slate-100 text-slate-600 dark:bg-slate-800 dark:text-slate-400"
                      }`}
                    >
                      {c.enabled ? "Connected" : "Not linked"}
                    </span>
                  </div>

                  {!isEditing ? (
                    <div className="mt-4 flex flex-wrap items-center gap-2">
                      <button
                        type="button"
                        onClick={() => openConnectorEditor(c)}
                        className="rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-800 dark:bg-teal-600 dark:hover:bg-teal-500"
                      >
                        {c.configured ? "Edit Settings" : "Connect"}
                      </button>
                      <button
                        type="button"
                        disabled={connBusy}
                        onClick={() => handleTestConnector(c.connector_type)}
                        className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
                      >
                        Test
                      </button>
                      {c.connector_type === "xero" && (
                        <button
                          type="button"
                          disabled={connBusy}
                          onClick={handleConnectXero}
                          className="inline-flex items-center gap-1.5 rounded-lg border border-teal-300 bg-teal-50 px-3 py-1.5 text-xs font-semibold text-teal-800 hover:bg-teal-100 disabled:opacity-50 dark:border-teal-800 dark:bg-teal-950/40 dark:text-teal-300"
                        >
                          <ExternalLink className="h-3.5 w-3.5" />
                          <span>
                            {xeroTenant ? "Reconnect Xero" : "Authorize Xero"}
                          </span>
                        </button>
                      )}
                    </div>
                  ) : (
                    <div className="mt-4 space-y-3 border-t border-slate-200 pt-4 dark:border-slate-800">
                      <label className="flex items-center gap-2 text-xs font-medium text-slate-800 dark:text-slate-200">
                        <input
                          type="checkbox"
                          checked={connEnabled}
                          onChange={(e) => setConnEnabled(e.target.checked)}
                          className="rounded border-slate-300 text-teal-700 focus:ring-teal-700"
                        />
                        <span>Enable this integration for approved invoices</span>
                      </label>

                      {c.connector_type === "xero" && (
                        <label className="flex items-center gap-2 text-xs font-medium text-slate-700 dark:text-slate-300">
                          <input
                            type="checkbox"
                            checked={xeroAutoPush}
                            onChange={(e) => setXeroAutoPush(e.target.checked)}
                            className="rounded border-slate-300 text-teal-700 focus:ring-teal-700"
                          />
                          <span>
                            Auto-push approved invoices to Xero (OFF by default)
                          </span>
                        </label>
                      )}

                      {meta.fields.map((f) => (
                        <div key={f.key}>
                          <label className="block text-[11px] font-semibold uppercase tracking-wide text-slate-500">
                            {f.label}
                          </label>
                          <input
                            type={f.secret ? "password" : "text"}
                            value={connConfig[f.key] || ""}
                            onChange={(e) =>
                              setConnConfig((prev) => ({
                                ...prev,
                                [f.key]: e.target.value,
                              }))
                            }
                            placeholder={f.placeholder}
                            className="mt-1 w-full rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs text-slate-900 focus:border-teal-700 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
                          />
                        </div>
                      ))}

                      <div className="flex items-center gap-2 pt-1">
                        <button
                          type="button"
                          disabled={connBusy}
                          onClick={() => handleSaveConnector(c.connector_type)}
                          className="rounded-lg bg-teal-700 px-3.5 py-1.5 text-xs font-semibold text-white hover:bg-teal-800 disabled:opacity-50"
                        >
                          Save
                        </button>
                        <button
                          type="button"
                          onClick={() => setEditingConnector(null)}
                          className="rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 dark:border-slate-700 dark:text-slate-300"
                        >
                          Cancel
                        </button>
                      </div>
                    </div>
                  )}
                </div>
              );
            })}
          </div>

          {/* Connector Delivery Log & Retry */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center justify-between border-b border-slate-200 px-5 py-4 dark:border-slate-800">
              <div>
                <h3 className="text-sm font-semibold text-slate-900 dark:text-white">
                  Delivery Log
                </h3>
                <p className="text-xs text-slate-500 dark:text-slate-400">
                  Every delivery attempt across Slack, Google Sheets, Excel, Word, and Xero.
                </p>
              </div>
              <span className="text-xs tabular-nums text-slate-500">
                {connectorLogsQuery.data?.total ?? 0} total
              </span>
            </div>

            {(connectorLogsQuery.data?.items || []).length === 0 ? (
              <div className="px-5 py-8 text-center text-xs text-slate-500 dark:text-slate-400">
                No deliveries recorded yet. Approve an invoice or push to Xero to view logs here.
              </div>
            ) : (
              <div className="overflow-x-auto">
                <table className="w-full text-left text-xs">
                  <thead className="border-b border-slate-200 bg-slate-50 uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
                    <tr>
                      <th className="px-4 py-2.5 font-semibold">Integration</th>
                      <th className="px-4 py-2.5 font-semibold">Status</th>
                      <th className="px-4 py-2.5 font-semibold">Attempt</th>
                      <th className="px-4 py-2.5 font-semibold">Details / Error</th>
                      <th className="px-4 py-2.5 font-semibold">When</th>
                      <th className="px-4 py-2.5 text-right font-semibold">Action</th>
                    </tr>
                  </thead>
                  <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                    {(connectorLogsQuery.data?.items || []).map((log) => {
                      const needsAttn = Boolean(
                        log.response_payload?.needs_attention
                      );
                      return (
                        <tr key={log.id}>
                          <td className="px-4 py-2.5 font-semibold text-slate-900 dark:text-white">
                            {log.connector_name}
                          </td>
                          <td className="px-4 py-2.5">
                            <span
                              className={`inline-flex items-center rounded-full px-2 py-0.5 text-[11px] font-semibold ${
                                log.status === "success"
                                  ? "bg-emerald-100 text-emerald-800 dark:bg-emerald-950/60 dark:text-emerald-300"
                                  : log.status === "retrying"
                                    ? "bg-amber-100 text-amber-800 dark:bg-amber-950/60 dark:text-amber-300"
                                    : "bg-rose-100 text-rose-800 dark:bg-rose-950/60 dark:text-rose-300"
                              }`}
                            >
                              {log.status}
                            </span>
                            {needsAttn && (
                              <span className="ml-1.5 inline-flex items-center rounded-full bg-amber-100 px-2 py-0.5 text-[11px] font-semibold text-amber-800 dark:bg-amber-950/60 dark:text-amber-300">
                                Needs attention
                              </span>
                            )}
                          </td>
                          <td className="px-4 py-2.5 tabular-nums text-slate-600 dark:text-slate-400">
                            #{log.attempt}
                          </td>
                          <td className="max-w-xs truncate px-4 py-2.5 text-slate-600 dark:text-slate-300">
                            {log.error_message ||
                              (log.response_payload?.external_id
                                ? `External ID: ${String(log.response_payload.external_id)}`
                                : "Delivered")}
                          </td>
                          <td className="px-4 py-2.5 text-slate-500">
                            {new Date(log.created_at).toLocaleString()}
                          </td>
                          <td className="px-4 py-2.5 text-right">
                            {log.status === "failed" && log.record_id && (
                              <button
                                type="button"
                                disabled={retryingLogId === log.id}
                                onClick={() => handleRetryLog(log.id)}
                                className="inline-flex items-center gap-1 rounded-md border border-slate-300 px-2.5 py-1 text-[11px] font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-slate-700 dark:text-slate-200 dark:hover:bg-slate-800"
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
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-2">
              <Cpu className="h-5 w-5 text-teal-700 dark:text-teal-400" />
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

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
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
          <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-teal-200 bg-teal-50/70 px-4 py-3 text-xs text-teal-900 dark:border-teal-900/60 dark:bg-teal-950/30 dark:text-teal-200">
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
              className="inline-flex items-center gap-1.5 rounded-lg border border-teal-300 bg-white px-2.5 py-1 text-xs font-semibold text-teal-800 hover:bg-teal-50 disabled:opacity-50 dark:border-teal-800 dark:bg-slate-900 dark:text-teal-300"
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
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Registered Companies
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.registered_companies}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Guest Workspaces
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.sandbox_workspaces}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
                  <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                    Total User Accounts
                  </div>
                  <div className="mt-1 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                    {creatorQuery.data.summary.total_users}
                  </div>
                </div>
                <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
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
                        ? "bg-teal-700 text-white dark:bg-teal-600"
                        : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-50 dark:border-slate-800 dark:bg-slate-900 dark:text-slate-300"
                    }`}
                  >
                    {f.label}
                  </button>
                ))}
              </div>

              <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
                <div className="overflow-x-auto">
                  <table className="w-full text-left text-sm">
                    <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-slate-800 dark:bg-slate-950/60 dark:text-slate-400">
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
                                      : "bg-teal-100 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300"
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