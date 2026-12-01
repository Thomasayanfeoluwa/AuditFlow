import { useQuery } from "@tanstack/react-query";
import { CheckCircle2, Cpu, Plug, Shield, Users } from "lucide-react";
import { fetchUsers } from "../api/client";

const CONNECTORS = [
  {
    name: "Slack",
    desc: "Sends review alerts and delivery notifications",
    mode: "Configured via Webhook",
  },
  {
    name: "Google Sheets",
    desc: "Appends approved invoice rows via Apps Script",
    mode: "Shared token protected",
  },
  {
    name: "Excel",
    desc: "Appends rows safely to local/shared workbook",
    mode: "Formula injection protected",
  },
  {
    name: "Word Report",
    desc: "Generates summary .docx export reports",
    mode: "Ready on demand",
  },
  {
    name: "Xero (Demo Company)",
    desc: "Creates DRAFT bills (ACCPAY) and checks totals",
    mode: "Auto-push OFF by default",
  },
];

export function Settings() {
  const usersQuery = useQuery({
    queryKey: ["admin-users"],
    queryFn: fetchUsers,
  });

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold text-slate-900 dark:text-white">
          Settings &amp; Administration
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Manage users, connected accounting tools, AI model choices, and safety
          limits.
        </p>
      </div>

      {/* Users & Roles */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center gap-2">
          <Users className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            Users &amp; Roles
          </h2>
        </div>

        <div className="mt-4 overflow-x-auto">
          <table className="w-full text-left text-sm">
            <thead className="border-b border-slate-200 text-xs uppercase text-slate-500 dark:border-slate-800 dark:text-slate-400">
              <tr>
                <th className="py-2 font-medium">Name</th>
                <th className="py-2 font-medium">Email</th>
                <th className="py-2 font-medium">Role</th>
              </tr>
            </thead>
            <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
              {(usersQuery.data || []).map((u) => (
                <tr key={u.id}>
                  <td className="py-2.5 font-medium text-slate-900 dark:text-white">
                    {u.name}
                  </td>
                  <td className="py-2.5 text-slate-600 dark:text-slate-300">
                    {u.email}
                  </td>
                  <td className="py-2.5">
                    <span className="rounded-md bg-indigo-50 px-2 py-0.5 text-xs font-semibold uppercase text-indigo-700 dark:bg-indigo-950/60 dark:text-indigo-300">
                      {u.role}
                    </span>
                  </td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      </div>

      <div className="grid gap-6 lg:grid-cols-2">
        {/* Connectors */}
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Plug className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Delivery Connectors
            </h2>
          </div>
          <div className="mt-4 space-y-3">
            {CONNECTORS.map((c) => (
              <div
                key={c.name}
                className="flex items-center justify-between rounded-lg border border-slate-200 p-3 dark:border-slate-800"
              >
                <div>
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">
                    {c.name}
                  </div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {c.desc}
                  </div>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full bg-slate-100 px-2.5 py-0.5 text-xs font-medium text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  <CheckCircle2 className="h-3.5 w-3.5 text-emerald-500" />
                  {c.mode}
                </span>
              </div>
            ))}
          </div>
        </div>

        {/* Models & Safety Limits */}
        <div className="space-y-6">
          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-2">
              <Cpu className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                AI Model Configuration
              </h2>
            </div>
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Reader 1 (Extractor)</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  gemini-3.5-flash-lite (Vision + Structured)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Reader 2 (Independent Check)</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  gpt-oss-120b (Groq / Fallbacks)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Investigator Agent</dt>
                <dd className="font-mono font-semibold text-slate-900 dark:text-white">
                  Read-only tools enabled
                </dd>
              </div>
            </dl>
          </div>

          <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
            <div className="flex items-center gap-2">
              <Shield className="h-5 w-5 text-amber-600 dark:text-amber-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Safety &amp; Cost Limits
              </h2>
            </div>
            <dl className="mt-4 space-y-2 text-xs">
              <div className="flex justify-between">
                <dt className="text-slate-500">Max Upload Size</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  25 MB per file (max 100 PDF pages)
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Max Investigator Tool Calls</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  5 calls / 30s timeout
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Max Modify Rounds</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  5 rounds before Admin review
                </dd>
              </div>
              <div className="flex justify-between">
                <dt className="text-slate-500">Document Retention</dt>
                <dd className="font-semibold text-slate-900 dark:text-white">
                  30 days (synthetic demo data)
                </dd>
              </div>
            </dl>
          </div>
        </div>
      </div>
    </div>
  );
}