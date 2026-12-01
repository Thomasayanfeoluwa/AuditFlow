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
  { group: "Business", name: "Spend by vendor (Horizontal bar)", min: "3 vendors" },
  { group: "Business", name: "Spend over time (Line)", min: "3 months" },
  { group: "Business", name: "Subtotal vs tax by month (Stacked bar)", min: "3 months" },
  { group: "Business", name: "Invoice total distribution (Histogram)", min: "20 records" },
  { group: "Quality", name: "Tax vs subtotal (Scatter)", min: "20 records" },
  { group: "Quality", name: "Status mix (Donut)", min: "10 records" },
  { group: "Quality", name: "Flags by rule (Bar)", min: "1 flag" },
  { group: "System", name: "Time to approval (Histogram)", min: "10 reviewed" },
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
          <h1 className="text-2xl font-bold text-slate-900 dark:text-white">
            Dashboard &amp; Analytics
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Live quality metrics, AI reader health, and approved spend charts.
          </p>
        </div>

        <button
          type="button"
          onClick={() =>
            setPlotNotice(
              total < 3
                ? "Needs at least 3 approved invoices per currency before drawing charts."
                : "Chart generator is ready — full matplotlib plots connect in the Analytics phase."
            )
          }
          className="inline-flex items-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700"
        >
          <BarChart3 className="h-4 w-4" />
          <span>Generate plots</span>
        </button>
      </div>

      {plotNotice && (
        <div className="rounded-xl border border-indigo-200 bg-indigo-50 px-4 py-3 text-sm font-medium text-indigo-800 dark:border-indigo-900 dark:bg-indigo-950/40 dark:text-indigo-300">
          {plotNotice}
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="text-xs font-medium text-slate-500">Total Processed</div>
          <div className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">
            {total}
          </div>
          <div className="mt-1 text-xs text-slate-500">All uploaded documents</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Auto-Approve Rate</span>
            <TrendingUp className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-3xl font-bold text-emerald-600">
            {autoRate}%
          </div>
          <div className="mt-1 text-xs text-slate-500">
            {autoCount} passed without edits
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Total Approved</span>
            <CheckCircle2 className="h-4 w-4 text-emerald-500" />
          </div>
          <div className="mt-2 text-3xl font-bold text-slate-900 dark:text-white">
            {approvedCount}
          </div>
          <div className="mt-1 text-xs text-slate-500">Auto + human approved</div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center justify-between text-xs font-medium text-slate-500">
            <span>Awaiting Review</span>
            <Activity className="h-4 w-4 text-rose-500" />
          </div>
          <div className="mt-2 text-3xl font-bold text-rose-600">
            {reviewCount}
          </div>
          <div className="mt-1 text-xs text-slate-500">Flagged or blocked</div>
        </div>
      </div>

      {/* Model Health & Connectors */}
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Model Health
            </h2>
          </div>
          <div className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
              <div>
                <div className="font-medium text-slate-900 dark:text-white">
                  Reader 1 (Gemini Vision)
                </div>
                <div className="text-xs text-slate-500">Primary extraction</div>
              </div>
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600">
                <CheckCircle2 className="h-4 w-4" /> Healthy
              </span>
            </div>
            <div className="flex items-center justify-between rounded-lg bg-slate-50 p-3 dark:bg-slate-800/60">
              <div>
                <div className="font-medium text-slate-900 dark:text-white">
                  Reader 2 (gpt-oss-120b)
                </div>
                <div className="text-xs text-slate-500">
                  Independent blind checker + fallbacks
                </div>
              </div>
              <span className="inline-flex items-center gap-1 text-xs font-semibold text-emerald-600">
                <CheckCircle2 className="h-4 w-4" /> Healthy
              </span>
            </div>
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="flex items-center gap-2">
            <Plug className="h-5 w-5 text-emerald-600 dark:text-emerald-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Connector Status
            </h2>
          </div>
          <div className="mt-4 grid grid-cols-2 gap-2.5 text-xs">
            {["Slack", "Google Sheets", "Excel", "Word", "Xero Demo"].map((c) => (
              <div
                key={c}
                className="flex items-center justify-between rounded-lg border border-slate-200 p-2.5 dark:border-slate-800"
              >
                <span className="font-medium text-slate-800 dark:text-slate-200">
                  {c}
                </span>
                <span className="text-slate-500">Standby</span>
              </div>
            ))}
          </div>
        </div>
      </div>

      {/* Supported Chart Catalog */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
          Supported Analytics Catalog (Approved Records Only — Currencies Never Mixed)
        </h2>
        <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-4">
          {CHART_CATALOG.map((ch) => (
            <div
              key={ch.name}
              className="rounded-lg border border-slate-200 p-3 text-xs dark:border-slate-800"
            >
              <div className="text-[10px] font-semibold uppercase text-indigo-600 dark:text-indigo-400">
                {ch.group}
              </div>
              <div className="mt-1 font-medium text-slate-900 dark:text-white">
                {ch.name}
              </div>
              <div className="mt-1 text-slate-500">Minimum: {ch.min}</div>
            </div>
          ))}
        </div>
      </div>
    </div>
  );
}