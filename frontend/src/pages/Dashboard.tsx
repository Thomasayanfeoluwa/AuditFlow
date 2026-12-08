import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import {
  Activity,
  BarChart3,
  CheckCircle2,
  Cpu,
  Plug,
  TrendingUp,
} from "lucide-react";
import { fetchPipelineOverview } from "../api/client";

const CHART_CATALOG = [
  { group: "Spend", name: "Spend by supplier (Horizontal bar)", min: "3 suppliers" },
  { group: "Spend", name: "Spend over time (Monthly line)", min: "3 months" },
  { group: "Spend", name: "Subtotal vs tax by month (Stacked bar)", min: "3 months" },
  { group: "Spend", name: "Invoice total distribution (Histogram)", min: "20 invoices" },
  { group: "Controls", name: "Tax vs subtotal (Scatter)", min: "20 invoices" },
  { group: "Controls", name: "Approval status mix (Donut)", min: "10 invoices" },
  { group: "Controls", name: "Flags by rule (Bar)", min: "1 flag" },
  { group: "Operations", name: "Time to approval (Histogram)", min: "10 reviewed" },
];

export function Dashboard() {
  const [plotNotice, setPlotNotice] = useState<string | null>(null);

  const overviewQuery = useQuery({
    queryKey: ["dashboard-overview"],
    queryFn: fetchPipelineOverview,
  });

  const ov = overviewQuery.data;
  const total = ov?.total_records || 0;
  const autoCount = ov?.by_status.auto_approved || 0;
  const approvedCount = (ov?.by_status.approved || 0) + autoCount;
  const reviewCount =
    (ov?.by_status.needs_review || 0) +
    (ov?.by_status.needs_review_note || 0) +
    (ov?.by_status.blocked || 0);
  const autoRate = total > 0 ? Math.round((autoCount / total) * 100) : 0;

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Financial Overview &amp; Controls
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Invoice volume, approval speed, verification health, and spend analytics.
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            setPlotNotice(
              total < 3
                ? "Needs at least 3 approved invoices per currency before generating charts."
                : "Chart generation will appear here once analytics reports are activated."
            )
          }
          className="inline-flex items-center gap-2 rounded-lg bg-teal-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-teal-800 dark:bg-teal-600 dark:hover:bg-teal-500"
        >
          <BarChart3 className="h-4 w-4" />
          <span>Generate Reports</span>
        </button>
      </div>

      {plotNotice && (
        <div className="rounded-xl border border-teal-200 bg-teal-50 px-4 py-3 text-sm font-medium text-teal-900 dark:border-teal-900 dark:bg-teal-950/40 dark:text-teal-300">
          {plotNotice}
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Total Documents
          </div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
            {total}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            All uploaded bills &amp; invoices
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            <span>Auto-Approve Rate</span>
            <TrendingUp className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />
          </div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-emerald-600 dark:text-emerald-400">
            {autoRate}%
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            {autoCount} passed all checks automatically
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            <span>Approved Bills</span>
            <CheckCircle2 className="h-4 w-4 text-teal-700 dark:text-teal-400" />
          </div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
            {approvedCount}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Auto-approved + human approved
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            <span>Awaiting Review</span>
            <Activity className="h-4 w-4 text-rose-600 dark:text-rose-400" />
          </div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-rose-600 dark:text-rose-400">
            {reviewCount}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Flagged or held for verification
          </div>
        </div>
      </div>

      {/* Verification Health & Connected Integrations */}
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-teal-700 dark:text-teal-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Verification Engines
            </h2>
          </div>
          <div className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
              <div>
                <div className="font-medium text-slate-900 dark:text-white">
                  Primary Document Reader
                </div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  Reads PDFs, scans, and spreadsheets
                </div>
              </div>
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-4 w-4" /> Healthy
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-slate-800 dark:bg-slate-950/60">
              <div>
                <div className="font-medium text-slate-900 dark:text-white">
                  Independent Cross-Check
                </div>
                <div className="text-xs text-slate-500 dark:text-slate-400">
                  Verifies totals and quotes blindly
                </div>
              </div>
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
                <CheckCircle2 className="h-4 w-4" /> Healthy
              </span>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Plug className="h-5 w-5 text-teal-700 dark:text-teal-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Connected Channels
            </h2>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2.5 text-xs">
            {[
              "Slack",
              "Google Sheets",
              "Excel Workbook",
              "Word Reports",
              "Xero Accounting",
            ].map((c) => (
              <div
                key={c}
                className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-slate-800 dark:bg-slate-950/50"
              >
                <span className="font-medium text-slate-800 dark:text-slate-200">
                  {c}
                </span>
                <span className="text-slate-500 dark:text-slate-400">Ready</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Report Catalog */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
          Financial &amp; Audit Reports (Approved Invoices Only — Separated by Currency)
        </h2>
        <div className="mt-3 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
          {CHART_CATALOG.map((ch) => (
            <div
              key={ch.name}
              className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 text-xs dark:border-slate-800 dark:bg-slate-950/40"
            >
              <div className="text-[10px] font-bold uppercase tracking-wider text-teal-700 dark:text-teal-400">
                {ch.group}
              </div>
              <div className="mt-1 font-medium text-slate-900 dark:text-white">
                {ch.name}
              </div>
              <div className="mt-1 text-slate-500 dark:text-slate-400">
                Requires: {ch.min}
              </div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}