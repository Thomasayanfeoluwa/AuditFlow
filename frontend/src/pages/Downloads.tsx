import { useState } from "react";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  CheckCircle2,
  Clock,
  Download,
  FileSpreadsheet,
  FileText,
  Loader2,
  RefreshCw,
} from "lucide-react";
import {
  createBackgroundExport,
  downloadExecutiveReportPdf,
  downloadFromSignedPath,
  downloadRecordPdf,
  downloadRecordsCsv,
  downloadRecordsExcel,
  downloadRecordsJson,
  fetchExportsHistory,
  fetchRecords,
  RecordSummary,
  triggerBlobDownload,
} from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

export function Downloads() {
  const queryClient = useQueryClient();
  const [statusFilter, setStatusFilter] = useState<string>("");
  const [search, setSearch] = useState<string>("");
  const [busyKey, setBusyKey] = useState<string | null>(null);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const recordsQuery = useQuery({
    queryKey: ["download-records", statusFilter, search],
    queryFn: () =>
      fetchRecords({
        status_filter: statusFilter || undefined,
        search: search.trim() || undefined,
        limit: 200,
      }),
  });

  const historyQuery = useQuery({
    queryKey: ["exports-history"],
    queryFn: fetchExportsHistory,
  });

  const records: RecordSummary[] = recordsQuery.data?.items || [];
  const totalCount = recordsQuery.data?.total ?? records.length;

  const activeFilters = {
    status_filter: statusFilter || undefined,
    search: search.trim() || undefined,
  };

  const runDownload = async (
    key: string,
    fn: () => Promise<{ blob: Blob; filename: string }>,
    label: string
  ) => {
    setBusyKey(key);
    setFeedback(null);
    try {
      const { blob, filename } = await fn();
      triggerBlobDownload(blob, filename);
      await queryClient.invalidateQueries({ queryKey: ["exports-history"] });
      setFeedback({ type: "success", text: `Downloaded ${label} (${filename}).` });
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : `${label} download failed.`,
      });
    } finally {
      setBusyKey(null);
    }
  };

  const handleQueueBackgroundExcel = async () => {
    setBusyKey("bg-xlsx");
    setFeedback(null);
    try {
      const job = await createBackgroundExport({
        export_type: "xlsx",
        ...activeFilters,
      });
      await queryClient.invalidateQueries({ queryKey: ["exports-history"] });
      setFeedback({
        type: "success",
        text: `Background export queued (ID: ${job.export_id.slice(0, 8)}). Link expires in 15 minutes — see Export History below.`,
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Could not queue background export.",
      });
    } finally {
      setBusyKey(null);
    }
  };

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Exports &amp; Evidence Packs
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Download audit-ready PDF evidence packs, multi-sheet Excel workbooks, CSV, and JSON.
            Every export is role-checked, formula-safe, and logged in the audit trail.
          </p>
        </div>

        <button
          type="button"
          disabled={busyKey === "bg-xlsx"}
          onClick={handleQueueBackgroundExcel}
          className="inline-flex items-center gap-2 rounded-lg border border-slate-300 bg-white px-3.5 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-50 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-900 dark:text-slate-200 dark:hover:bg-slate-800"
        >
          {busyKey === "bg-xlsx" ? (
            <Loader2 className="h-3.5 w-3.5 animate-spin" />
          ) : (
            <Clock className="h-3.5 w-3.5 text-teal-700 dark:text-teal-400" />
          )}
          <span>Queue Background Excel Job</span>
        </button>
      </div>

      {feedback && (
        <div
          className={`flex items-center gap-2 rounded-xl border px-4 py-3 text-sm font-medium ${
            feedback.type === "success"
              ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
              : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
          }`}
        >
          {feedback.type === "success" ? (
            <CheckCircle2 className="h-4 w-4 shrink-0" />
          ) : (
            <AlertCircle className="h-4 w-4 shrink-0" />
          )}
          <span>{feedback.text}</span>
        </div>
      )}

      {/* Filter Bar */}
      <div className="flex flex-wrap items-center gap-3 rounded-xl border border-slate-200 bg-white p-4 shadow-xs dark:border-slate-800 dark:bg-slate-900">
        <input
          type="search"
          value={search}
          onChange={(e) => setSearch(e.target.value)}
          placeholder="Filter by vendor, invoice #, or filename..."
          className="min-w-[220px] flex-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-900 focus:border-teal-700 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
        />
        <select
          aria-label="Filter by status"
          value={statusFilter}
          onChange={(e) => setStatusFilter(e.target.value)}
          className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-sm text-slate-800 focus:border-teal-700 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-slate-200"
        >
          <option value="">All Statuses</option>
          <option value="approved">Approved (Human)</option>
          <option value="auto_approved">Auto-Approved</option>
          <option value="needs_review">Needs Review</option>
          <option value="blocked">Blocked</option>
          <option value="rejected">Rejected</option>
        </select>
        <span className="text-xs font-medium tabular-nums text-slate-500">
          {totalCount} matching record(s)
        </span>
      </div>

      {/* Bulk Export Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <button
          type="button"
          disabled={busyKey !== null || totalCount === 0}
          onClick={() =>
            runDownload("csv", () => downloadRecordsCsv(activeFilters), "CSV export")
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-teal-600 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-teal-500"
        >
          {busyKey === "csv" ? (
            <Loader2 className="h-6 w-6 animate-spin text-emerald-600" />
          ) : (
            <FileSpreadsheet className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
          )}
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Export CSV
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Formula-safe flat ledger ({totalCount})
          </div>
        </button>

        <button
          type="button"
          disabled={busyKey !== null || totalCount === 0}
          onClick={() =>
            runDownload("json", () => downloadRecordsJson(activeFilters), "JSON export")
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-teal-600 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-teal-500"
        >
          {busyKey === "json" ? (
            <Loader2 className="h-6 w-6 animate-spin text-blue-600" />
          ) : (
            <Download className="h-6 w-6 text-blue-700 dark:text-blue-400" />
          )}
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Export JSON
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Nested line items &amp; decisions ({totalCount})
          </div>
        </button>

        <button
          type="button"
          disabled={busyKey !== null || totalCount === 0}
          onClick={() =>
            runDownload("xlsx", () => downloadRecordsExcel(activeFilters), "Excel workbook")
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-teal-600 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-teal-500"
        >
          {busyKey === "xlsx" ? (
            <Loader2 className="h-6 w-6 animate-spin text-sky-600" />
          ) : (
            <FileSpreadsheet className="h-6 w-6 text-sky-600 dark:text-sky-400" />
          )}
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Excel Workbook (.xlsx)
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Sheets: Records, Flags, Decisions, Summary
          </div>
        </button>

        <button
          type="button"
          disabled={busyKey !== null}
          onClick={() =>
            runDownload(
              "report-pdf",
              () => downloadExecutiveReportPdf(statusFilter || undefined),
              "Executive Report PDF"
            )
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-teal-600 disabled:opacity-50 dark:border-slate-800 dark:bg-slate-900 dark:hover:border-teal-500"
        >
          {busyKey === "report-pdf" ? (
            <Loader2 className="h-6 w-6 animate-spin text-rose-600" />
          ) : (
            <FileText className="h-6 w-6 text-rose-600 dark:text-rose-400" />
          )}
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Executive Report PDF
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            KPI table, charts &amp; attention items
          </div>
        </button>
      </div>

      {/* Per-Record Evidence Packs */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Per-Invoice Evidence Packs (PDF)
          </h2>
        </div>
        {records.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
            No invoices matched your filter.
          </div>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {records.map((rec) => {
              const rowKey = `pdf-${rec.id}`;
              return (
                <div
                  key={rec.id}
                  className="flex flex-wrap items-center justify-between gap-3 px-4 py-3 hover:bg-slate-50/70 dark:hover:bg-slate-800/40"
                >
                  <div>
                    <div className="text-sm font-medium text-slate-900 dark:text-white">
                      {rec.filename}
                    </div>
                    <div className="text-xs tabular-nums text-slate-500 dark:text-slate-400">
                      {rec.vendor || "Unknown supplier"} •{" "}
                      {rec.invoice_number || "No #"} •{" "}
                      {rec.total ? `${rec.currency || ""} ${rec.total}` : "—"}
                    </div>
                  </div>
                  <div className="flex items-center gap-3">
                    <StatusBadge status={rec.status} />
                    <button
                      type="button"
                      disabled={busyKey !== null}
                      onClick={() =>
                        runDownload(
                          rowKey,
                          () => downloadRecordPdf(rec.id),
                          `Evidence PDF for ${rec.filename}`
                        )
                      }
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-teal-700 hover:text-teal-800 disabled:opacity-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-200"
                    >
                      {busyKey === rowKey ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileText className="h-3.5 w-3.5" />
                      )}
                      <span>Evidence PDF</span>
                    </button>
                  </div>
                </div>
              );
            })}
          </div>
        )}
      </div>

      {/* Export Audit History */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
        <div className="flex items-center justify-between border-b border-slate-200 px-4 py-3 dark:border-slate-800">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Recent Exports History
          </h2>
          <button
            type="button"
            onClick={() => void historyQuery.refetch()}
            className="inline-flex items-center gap-1 rounded border border-slate-300 px-2 py-1 text-xs font-medium text-slate-600 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300"
          >
            <RefreshCw
              className={`h-3 w-3 ${historyQuery.isFetching ? "animate-spin" : ""}`}
            />
            <span>Refresh</span>
          </button>
        </div>
        {(historyQuery.data || []).length === 0 ? (
          <div className="p-6 text-center text-xs text-slate-500 dark:text-slate-400">
            No downloads recorded yet.
          </div>
        ) : (
          <div className="divide-y divide-slate-200 text-xs dark:divide-slate-800">
            {(historyQuery.data || []).map((item) => (
              <div
                key={item.id}
                className="flex flex-wrap items-center justify-between gap-2 px-4 py-2.5"
              >
                <div>
                  <span className="font-semibold uppercase text-slate-800 dark:text-slate-200">
                    {item.export_type}
                  </span>
                  <span className="ml-2 text-slate-500">
                    {item.record_count ?? 0} record(s) · by {item.user_id}
                  </span>
                </div>
                <div className="flex items-center gap-3">
                  <span className="text-slate-500">
                    {new Date(item.created_at).toLocaleString()}
                  </span>
                  {item.download_url && (
                    <button
                      type="button"
                      onClick={() =>
                        runDownload(
                          `hist-${item.id}`,
                          () =>
                            downloadFromSignedPath(
                              item.download_url!,
                              `export_${item.id.slice(0, 8)}`
                            ),
                          item.export_type
                        )
                      }
                      className="inline-flex items-center gap-1 rounded border border-teal-300 bg-teal-50 px-2 py-1 font-semibold text-teal-800 hover:bg-teal-100 dark:border-teal-800 dark:bg-teal-950/40 dark:text-teal-300"
                    >
                      <Download className="h-3 w-3" />
                      <span>Download</span>
                    </button>
                  )}
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}