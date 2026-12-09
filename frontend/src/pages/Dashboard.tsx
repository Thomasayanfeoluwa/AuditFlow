import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Link } from "react-router-dom";
import {
  Activity,
  AlertCircle,
  BarChart3,
  CheckCircle2,
  Cpu,
  Download,
  Loader2,
  Plug,
  TrendingUp,
} from "lucide-react";
import {
  fetchConnectors,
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
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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
                className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#222733] dark:bg-[#12151C]"
              >
                <div className="flex items-center justify-between gap-2 border-b border-slate-200 px-4 py-3 dark:border-[#222733]">
                  <div className="min-w-0">
                    <div className="flex items-center gap-2">
                      <span className="rounded-md bg-blue-50 px-2 py-0.5 text-[10px] font-bold uppercase tracking-wider text-blue-700 dark:bg-blue-500/10 dark:text-blue-400">
                        {chart.group}
                      </span>
                      {chart.currency && (
                        <span className="rounded-md bg-slate-100 px-2 py-0.5 text-[10px] font-semibold text-slate-700 dark:bg-[#171B24] dark:text-slate-300">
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
                    className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-[#262C3A] dark:bg-[#171B24] dark:text-slate-200 dark:hover:bg-[#1E2330]"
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
        <details className="rounded-xl border border-slate-200 bg-white p-4 text-xs dark:border-[#222733] dark:bg-[#12151C]">
          <summary className="cursor-pointer font-semibold text-slate-700 dark:text-slate-300">
            {plotsData.skipped.length} chart check
            {plotsData.skipped.length === 1 ? "" : "s"} skipped (minimum data requirements not yet met)
          </summary>
          <div className="mt-3 grid gap-2 sm:grid-cols-2 lg:grid-cols-3">
            {plotsData.skipped.map((s, idx) => (
              <div
                key={`${s.chart_key}-${s.currency}-${idx}`}
                className="rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-[#222733] dark:bg-[#0E1117]"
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
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
          <div className="flex items-center gap-2">
            <Cpu className="h-5 w-5 text-blue-600 dark:text-blue-400" />
            <h2 className="text-base font-semibold text-slate-900 dark:text-white">
              Verification Engines
            </h2>
          </div>
          <div className="mt-4 space-y-3 text-sm">
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-[#222733] dark:bg-[#0E1117]/60">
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
            <div className="flex items-center justify-between rounded-lg border border-slate-200/80 bg-slate-50 p-3 dark:border-[#222733] dark:bg-[#0E1117]/60">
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

        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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
            <div className="mt-4 h-24 animate-pulse rounded-lg bg-slate-100 dark:bg-[#0E1117]" />
          ) : enabledConnectors.length === 0 ? (
            <div className="mt-4 rounded-lg border border-dashed border-slate-200 p-4 text-xs text-slate-500 dark:border-[#222733] dark:text-slate-400">
              No channels connected yet.{" "}
              <Link
                to="/settings"
                className="font-semibold text-blue-600 hover:underline dark:text-blue-400"
              >
                Connect apps in Settings
              </Link>{" "}
              (Composio 1-click OAuth &amp; exports).
            </div>
          ) : (
            <div className="mt-4 grid grid-cols-2 gap-2.5 text-xs">
              {enabledConnectors.map((c) => (
                <div
                  key={c.connector_type}
                  className="flex items-center justify-between rounded-lg border border-slate-200 bg-slate-50/70 p-2.5 dark:border-[#222733] dark:bg-[#0E1117]/50"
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
      <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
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
                    : "bg-slate-100 text-slate-600 hover:bg-slate-200 dark:bg-[#171B24] dark:text-slate-300 dark:hover:bg-[#1E2330]"
                }`}
              >
                {grp}
              </button>
            ))}
          </div>
        </div>

        {catalogQuery.isLoading ? (
          <div className="mt-4 h-32 animate-pulse rounded-lg bg-slate-100 dark:bg-[#0E1117]" />
        ) : (
          <div className="mt-4 grid gap-2.5 sm:grid-cols-2 lg:grid-cols-4">
            {filteredCatalog.map((ch) => (
              <div
                key={ch.key}
                className="rounded-lg border border-slate-200 bg-slate-50/50 p-3 text-xs dark:border-[#222733] dark:bg-[#0E1117]/40"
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
