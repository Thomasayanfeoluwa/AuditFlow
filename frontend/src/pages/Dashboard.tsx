import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertCircle,
  BarChart3,
  CheckCircle2,
  Clock,
  Coins,
  Cpu,
  Download,
  Loader2,
  Plug,
  RefreshCw,
  ShieldCheck,
  TrendingUp,
} from "lucide-react";
import {
  fetchConnectors,
  fetchMetrics,
  fetchPipelineOverview,
  fetchPlotCatalog,
  generatePlots,
  GeneratePlotsResponse,
  getStoredUser,
} from "../api/client";

const CONNECTOR_LABELS: Record<string, string> = {
  slack: "Slack",
  sheets: "Google Sheets",
  excel: "Excel Workbook",
  word: "Word Reports",
  xero: "Xero Accounting",
  quickbooks: "QuickBooks Online",
  dropbox: "Dropbox",
  outlook: "Microsoft Outlook",
  onedrive: "OneDrive",
  gmail: "Gmail",
  google_drive: "Google Drive",
  box: "Box",
  zoho_books: "Zoho Books",
  freshbooks: "FreshBooks",
  teams: "Microsoft Teams",
  notion: "Notion",
  airtable: "Airtable",
};

function formatPct(ratio: number | null | undefined, digits = 1): string {
  if (ratio === null || ratio === undefined) return "—";
  return `${(ratio * 100).toFixed(digits)}%`;
}

function formatDurationSec(sec: number | null | undefined): string {
  if (sec === null || sec === undefined) return "—";
  if (sec < 60) return `${sec.toFixed(1)}s`;
  const mins = sec / 60;
  if (mins < 60) return `${mins.toFixed(1)}m`;
  return `${(mins / 60).toFixed(1)}h`;
}

function formatUsd(val: number | null | undefined): string {
  if (val === null || val === undefined) return "$0.0000";
  return `$${val.toFixed(4)}`;
}

export function Dashboard() {
  const user = getStoredUser();
  const isAdmin = user?.role === "admin";

  const [generating, setGenerating] = useState(false);
  const [plotError, setPlotError] = useState<string | null>(null);
  const [plotsData, setPlotsData] = useState<GeneratePlotsResponse | null>(null);
  const [groupFilter, setGroupFilter] = useState<string>("All");

  const overviewQuery = useQuery({
    queryKey: ["dashboard-overview"],
    queryFn: fetchPipelineOverview,
  });

  const metricsQuery = useQuery({
    queryKey: ["dashboard-metrics"],
    queryFn: fetchMetrics,
  });

  const catalogQuery = useQuery({
    queryKey: ["plots-catalog"],
    queryFn: fetchPlotCatalog,
  });

  const connectorsQuery = useQuery({
    queryKey: ["dashboard-connectors"],
    queryFn: fetchConnectors,
    enabled: isAdmin,
  });

  const handleGenerateReports = async () => {
    setGenerating(true);
    setPlotError(null);
    try {
      const res = await generatePlots();
      setPlotsData(res);
    } catch (err) {
      setPlotError(
        err instanceof Error ? err.message : "Could not generate analytics reports."
      );
    } finally {
      setGenerating(false);
    }
  };

  const ov = overviewQuery.data;
  const m = metricsQuery.data;
  const total = ov?.total_records || 0;
  const autoCount = ov?.by_status.auto_approved || 0;
  const approvedCount = (ov?.by_status.approved || 0) + autoCount;
  const reviewCount =
    (ov?.by_status.needs_review || 0) +
    (ov?.by_status.needs_review_note || 0) +
    (ov?.by_status.blocked || 0);
  const autoRate = total > 0 ? Math.round((autoCount / total) * 100) : 0;

  const catalog = catalogQuery.data || [];
  const groups = ["All", ...Array.from(new Set(catalog.map((c) => c.group)))];
  const filteredCatalog =
    groupFilter === "All"
      ? catalog
      : catalog.filter((c) => c.group === groupFilter);

  const enabledConnectors = (connectorsQuery.data || []).filter((c) => c.enabled);

  const stageEntries = m ? Object.entries(m.operations.stage_latency) : [];
  const correctionEntries = m
    ? Object.entries(m.quality.corrections_by_field).sort((a, b) => b[1] - a[1])
    : [];
  const examFieldEntries = m?.exam
    ? Object.entries(m.exam.field_accuracy)
    : [];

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
          disabled={generating}
          onClick={handleGenerateReports}
          className="inline-flex items-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-blue-600/20 transition hover:bg-blue-700 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
        >
          {generating ? (
            <Loader2 className="h-4 w-4 animate-spin" />
          ) : (
            <BarChart3 className="h-4 w-4" />
          )}
          <span>{generating ? "Generating Charts..." : "Generate Reports"}</span>
        </button>
      </div>

      {plotError && (
        <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-sm font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300">
          <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
          <span>{plotError}</span>
        </div>
      )}

      {plotsData && (
        <div className="rounded-xl border border-blue-200 bg-blue-50/80 px-4 py-3 text-sm font-medium text-blue-900 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-300">
          Generated <strong>{plotsData.total_generated}</strong> chart
          {plotsData.total_generated === 1 ? "" : "s"}
          {plotsData.currencies_detected.length > 0
            ? ` across ${plotsData.currencies_detected.join(", ")}`
            : ""}
          {plotsData.total_skipped > 0
            ? ` (${plotsData.total_skipped} skipped due to minimum data guards)`
            : "."}
        </div>
      )}

      {/* KPI Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <div className="flex items-center justify-between text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            <span>Approved Bills</span>
            <CheckCircle2 className="h-4 w-4 text-blue-600 dark:text-blue-400" />
          </div>
          <div className="mt-2 text-3xl font-bold tabular-nums text-slate-900 dark:text-white">
            {approvedCount}
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Auto-approved + human approved
          </div>
        </div>

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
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

      {/* Observability, Accuracy & Cost Panel */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <div className="flex items-center gap-2">
              <ShieldCheck className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Observability, Quality &amp; Cost Metrics
              </h2>
            </div>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Live database metrics, human corrections, stage latencies, and latest exam gate scores.
            </p>
          </div>

          <div className="flex flex-wrap items-center gap-2">
            {m && (
              <>
                <span
                  className={`inline-flex items-center gap-1 rounded-lg px-2.5 py-1 text-xs font-semibold ${
                    m.observability.langfuse_enabled
                      ? "bg-emerald-50 text-emerald-700 dark:bg-emerald-500/10 dark:text-emerald-400"
                      : "bg-amber-50 text-amber-700 dark:bg-amber-500/10 dark:text-amber-300"
                  }`}
                >
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  {m.observability.langfuse_enabled
                    ? "LangFuse Tracing On"
                    : "LangFuse Keys Not Set"}
                </span>
                <span className="rounded-lg bg-slate-100 px-2.5 py-1 text-xs font-semibold text-slate-700 dark:bg-[#10223D] dark:text-slate-300">
                  Input Masking: {m.observability.input_masking_enabled ? "On" : "Off"}
                </span>
              </>
            )}
            <button
              type="button"
              onClick={() => metricsQuery.refetch()}
              disabled={metricsQuery.isFetching}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-[#1E3352] dark:bg-[#10223D] dark:text-slate-200 dark:hover:bg-[#162D4F]"
            >
              <RefreshCw
                className={`h-3.5 w-3.5 ${metricsQuery.isFetching ? "animate-spin" : ""}`}
              />
              <span>Refresh</span>
            </button>
          </div>
        </div>

        {metricsQuery.isLoading ? (
          <div className="mt-4 grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
            {[0, 1, 2, 3, 4, 5].map((i) => (
              <div
                key={i}
                className="h-24 animate-pulse rounded-lg bg-slate-100 dark:bg-[#071324]"
              />
            ))}
          </div>
        ) : metricsQuery.isError || !m ? (
          <div className="mt-4 rounded-lg border border-rose-200 bg-rose-50 px-4 py-3 text-xs text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/30 dark:text-rose-300">
            Could not load system metrics right now. Click Refresh to retry.
          </div>
        ) : (
          <div className="mt-5 space-y-5">
            {/* 6 Headline Observability Cards */}
            <div className="grid gap-3 sm:grid-cols-2 lg:grid-cols-3">
              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Silent Error Rate (Exam)
                </div>
                <div
                  className={`mt-1.5 text-2xl font-bold tabular-nums ${
                    m.quality.silent_error_rate === 0
                      ? "text-emerald-600 dark:text-emerald-400"
                      : "text-rose-600 dark:text-rose-400"
                  }`}
                >
                  {formatPct(m.quality.silent_error_rate)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Safety catch: {formatPct(m.quality.safety_catch_rate)} · Routing:{" "}
                  {formatPct(m.quality.routing_accuracy)}
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Second-Reader Catch Rate
                </div>
                <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {formatPct(m.quality.second_reader_catch_rate)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {m.quality.second_reader_flagged} flagged by R14 (
                  {m.quality.extra_reviews_from_second_reader} caught only by Reader 2)
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Human Correction Rate
                </div>
                <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {formatPct(m.quality.human_correction_rate)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {m.decisions.reviewed_records} reviewed · avg{" "}
                  {m.decisions.avg_modify_rounds} modify rounds
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  <span>Time to Approval</span>
                  <Clock className="h-3.5 w-3.5 text-blue-500" />
                </div>
                <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {formatDurationSec(m.operations.time_to_approval_median_sec)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Median · p95:{" "}
                  {formatDurationSec(m.operations.time_to_approval_p95_sec)}
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="flex items-center justify-between text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  <span>Avg AI Cost / Doc</span>
                  <Coins className="h-3.5 w-3.5 text-amber-500" />
                </div>
                <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {formatUsd(m.operations.avg_cost_per_doc_usd)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  Total recorded: {formatUsd(m.operations.total_cost_usd)} ·{" "}
                  {m.operations.investigator.avg_tool_calls_per_doc} agent calls/doc
                </div>
              </div>

              <div className="rounded-lg border border-slate-200 bg-slate-50/70 p-3.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
                <div className="text-[11px] font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
                  Delivery &amp; Chat Health
                </div>
                <div className="mt-1.5 text-2xl font-bold tabular-nums text-slate-900 dark:text-white">
                  {formatPct(m.connectors.success_rate)}
                </div>
                <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                  {m.connectors.success_count}/{m.connectors.total_attempts} deliveries ·
                  Chat thumbs-up: {formatPct(m.chat.thumbs_up_rate)}
                </div>
              </div>
            </div>

            {/* Stage Latency & Exam / Field Breakdown */}
            <div className="grid gap-4 lg:grid-cols-2">
              <div className="rounded-lg border border-slate-200 p-3.5 dark:border-[#1E3352]">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300">
                  Pipeline Stage Latency (ms)
                </h3>
                {stageEntries.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                    No completed pipeline steps recorded in this workspace yet.
                  </p>
                ) : (
                  <div className="mt-2.5 overflow-x-auto">
                    <table className="w-full text-left text-xs">
                      <thead>
                        <tr className="border-b border-slate-200 text-[11px] text-slate-500 dark:border-[#1E3352] dark:text-slate-400">
                          <th className="py-1.5 pr-3 font-semibold">Step</th>
                          <th className="py-1.5 pr-3 font-semibold">Runs</th>
                          <th className="py-1.5 pr-3 font-semibold">Median</th>
                          <th className="py-1.5 pr-3 font-semibold">p95</th>
                          <th className="py-1.5 font-semibold">Failed</th>
                        </tr>
                      </thead>
                      <tbody className="divide-y divide-slate-100 dark:divide-[#1E3352]/60">
                        {stageEntries.map(([step, st]) => (
                          <tr key={step}>
                            <td className="py-1.5 pr-3 font-medium text-slate-800 dark:text-slate-200">
                              {step}
                            </td>
                            <td className="py-1.5 pr-3 tabular-nums text-slate-600 dark:text-slate-300">
                              {st.finished}
                            </td>
                            <td className="py-1.5 pr-3 tabular-nums text-slate-600 dark:text-slate-300">
                              {st.median_ms !== null ? `${st.median_ms} ms` : "—"}
                            </td>
                            <td className="py-1.5 pr-3 tabular-nums text-slate-600 dark:text-slate-300">
                              {st.p95_ms !== null ? `${st.p95_ms} ms` : "—"}
                            </td>
                            <td
                              className={`py-1.5 tabular-nums font-semibold ${
                                st.failed > 0
                                  ? "text-rose-600 dark:text-rose-400"
                                  : "text-slate-500 dark:text-slate-400"
                              }`}
                            >
                              {st.failed}
                            </td>
                          </tr>
                        ))}
                      </tbody>
                    </table>
                  </div>
                )}
              </div>

              <div className="rounded-lg border border-slate-200 p-3.5 dark:border-[#1E3352]">
                <h3 className="text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-300">
                  Latest Exam Field Accuracy &amp; Human Edits
                </h3>
                {examFieldEntries.length === 0 && correctionEntries.length === 0 ? (
                  <p className="mt-2 text-xs text-slate-500 dark:text-slate-400">
                    Run <code className="rounded bg-slate-100 px-1 dark:bg-[#10223D]">python -m eval.run_eval</code>{" "}
                    or submit human edits to populate field metrics.
                  </p>
                ) : (
                  <div className="mt-2.5 space-y-3">
                    {examFieldEntries.length > 0 && (
                      <div className="flex flex-wrap gap-1.5">
                        {examFieldEntries.map(([field, acc]) => (
                          <span
                            key={field}
                            className="rounded-md border border-slate-200 bg-slate-50 px-2 py-1 text-[11px] font-medium text-slate-700 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-300"
                          >
                            {field}:{" "}
                            <strong className="text-slate-900 dark:text-white">
                              {formatPct(acc)}
                            </strong>
                          </span>
                        ))}
                      </div>
                    )}
                    {correctionEntries.length > 0 && (
                      <div className="text-xs text-slate-600 dark:text-slate-300">
                        <span className="font-semibold">Most edited fields: </span>
                        {correctionEntries
                          .slice(0, 5)
                          .map(([field, cnt]) => `${field} (${cnt})`)
                          .join(", ")}
                      </div>
                    )}
                    {m.exam && (
                      <div className="text-[11px] text-slate-500 dark:text-slate-400">
                        Exam run: {m.exam.file} ({m.exam.doc_count} docs, mode:{" "}
                        {m.exam.mode || "—"}, split: {m.exam.split || "—"})
                      </div>
                    )}
                  </div>
                )}
              </div>
            </div>
          </div>
        )}
      </div>

      {/* Generated Charts Grid */}
      {plotsData && plotsData.generated.length > 0 && (
        <div className="space-y-4">
          <h2 className="text-base font-semibold text-slate-900 dark:text-white">
            Generated Analytics Charts
          </h2>
          <div className="grid gap-5 lg:grid-cols-2">
            {plotsData.generated.map((chart) => (
              <div
                key={`${chart.chart_key}-${chart.currency || "ALL"}-${chart.filename}`}
                className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]"
              >
                <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 dark:border-[#1E3352]">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="rounded-md bg-blue-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-blue-700 dark:bg-blue-500/10 dark:text-blue-400">
                        {chart.group}
                      </span>
                      {chart.currency && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700 dark:bg-[#10223D] dark:text-slate-300">
                          {chart.currency}
                        </span>
                      )}
                    </div>
                    <h3 className="mt-1 truncate text-sm font-semibold text-slate-900 dark:text-white">
                      {chart.title}
                    </h3>
                  </div>

                  <a
                    href={chart.base64_image}
                    download={chart.filename}
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-[#10223D] dark:text-slate-200 dark:hover:bg-[#162D4F]"
                  >
                    <Download className="h-3.5 w-3.5" />
                    <span>PNG</span>
                  </a>
                </div>
                <div className="bg-white p-3">
                  <img
                    src={chart.base64_image}
                    alt={chart.title}
                    className="h-auto w-full rounded-lg object-contain"
                  />
                </div>
              </div>
            ))}
          </div>
        </div>
      )}

      {/* Skipped Charts Notice */}
      {plotsData && plotsData.skipped.length > 0 && (
        <details className="rounded-xl border border-slate-200 bg-white p-4 text-xs dark:border-[#1E3352] dark:bg-[#0B192E]">
          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-300">
            {plotsData.skipped.length} chart check
            {plotsData.skipped.length === 1 ? "" : "s"} skipped (minimum data requirements not yet met)
          </summary>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {plotsData.skipped.map((s, idx) => (
              <div
                key={`${s.chart_key}-${s.currency}-${idx}`}
                className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]"
              >
                <div className="font-semibold text-slate-800 dark:text-slate-200">
                  {s.chart_key.replace(/_/g, " ")} ({s.currency})
                </div>
                <div className="mt-0.5 text-slate-500 dark:text-slate-400">
                  {s.reason}
                </div>
              </div>
            ))}
          </div>
        </details>
      )}

      {/* Verification Health & Connected Integrations */}
      <div className="grid gap-6 lg:grid-cols-2">
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Verification Engines
            </h2>
          </div>
          <div className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-[#1E3352] dark:bg-[#071324]/60">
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
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-[#1E3352] dark:bg-[#071324]/60">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <div className="flex items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Plug className="h-5 w-5 text-blue-600 dark:text-blue-400" />
              <h2 className="text-base font-semibold text-slate-900 dark:text-white">
                Connected Channels
              </h2>
            </div>
            {isAdmin && (
              <Link
                to="/settings"
                className="text-xs font-semibold text-blue-600 hover:underline dark:text-blue-400"
              >
                Manage →
              </Link>
            )}
          </div>

          {!isAdmin ? (
            <p className="mt-4 text-xs text-slate-500 dark:text-slate-400">
              Workspace integrations are managed by your company Admin in Settings.
            </p>
          ) : connectorsQuery.isLoading ? (
            <div className="mt-4 h-24 animate-pulse rounded-lg bg-slate-100 dark:bg-[#071324]" />
          ) : enabledConnectors.length === 0 ? (
            <div className="mt-4 rounded-lg border border-dashed border-slate-200 p-4 text-xs text-slate-500 dark:border-[#1E3352] dark:text-slate-400">
              No channels connected yet.{" "}
              <Link
                to="/settings"
                className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
              >
                Connect apps in Settings
              </Link>{" "}
              (Composio cloud integrations &amp; exports).
            </div>
          ) : (
            <div className="mt-4 grid grid-cols-2 gap-2.5 text-xs">
              {enabledConnectors.map((c) => (
                <div
                  key={c.connector_type}
                  className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]/50"
                >
                  <span className="truncate font-medium text-slate-800 dark:text-slate-200">
                    {CONNECTOR_LABELS[c.connector_type] || c.connector_type}
                  </span>
                  <span className="shrink-0 font-semibold text-emerald-600 dark:text-emerald-400">
                    Connected
                  </span>
                </div>
              ))}
            </div>
          )}
        </div>
      </div>

      {/* Live Report Catalog (13 Charts) */}
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div>
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Financial &amp; Audit Reports ({catalog.length} Supported Charts)
            </h2>
            <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
              Approved invoices only — currency-specific charts are automatically separated by currency.
            </p>
          </div>
          <div className="flex flex-wrap gap-1.5">
            {groups.map((grp) => (
              <button
                key={grp}
                type="button"
                onClick={() => setGroupFilter(grp)}
                className={`rounded-lg px-2.5 py-1 text-xs font-semibold transition ${
                  groupFilter === grp
                    ? "bg-blue-600 text-white"
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-[#10223D] dark:text-slate-300 dark:hover:bg-[#162D4F]"
                }`}
              >
                {grp}
              </button>
            ))}
          </div>
        </div>

        {catalogQuery.isLoading ? (
          <div className="mt-4 h-32 animate-pulse rounded-lg bg-slate-100 dark:bg-[#071324]" />
        ) : (
          <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {filteredCatalog.map((ch) => (
              <div
                key={ch.key}
                className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 text-xs dark:border-[#1E3352] dark:bg-[#071324]/40"
              >
                <div className="flex items-center justify-between gap-2">
                  <span className="text-[10px] font-bold uppercase tracking-wider text-blue-600 dark:text-blue-400">
                    {ch.group}
                  </span>
                  <span className="text-[10px] font-medium text-slate-400">
                    {ch.chart_type}
                  </span>
                </div>
                <div className="mt-1 font-semibold text-slate-900 dark:text-white">
                  {ch.name}
                </div>
                <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  {ch.description}
                </div>
                <div className="mt-1.5 text-[10px] font-medium text-slate-500 dark:text-slate-400">
                  Requires: {ch.min_data_desc}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}