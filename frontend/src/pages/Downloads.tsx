import { useState } from "react";
import { useQuery } from "@tanstack/react-query";
import { Download, FileSpreadsheet, FileText } from "lucide-react";
import { fetchRecords, RecordSummary } from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

function csvSafeCell(val: string | null | undefined): string {
  const s = String(val ?? "");
  const safe = /^[=+\-@]/.test(s) ? `'${s}` : s;
  return `"${safe.replace(/"/g, '""')}"`;
}

function downloadTextFile(filename: string, content: string, mime: string) {
  const blob = new Blob([content], { type: mime });
  const url = URL.createObjectURL(blob);
  const a = document.createElement("a");
  a.href = url;
  a.download = filename;
  a.click();
  URL.revokeObjectURL(url);
}

export function Downloads() {
  const [notice, setNotice] = useState<string | null>(null);

  const recordsQuery = useQuery({
    queryKey: ["download-records"],
    queryFn: () => fetchRecords({ limit: 200 }),
  });

  const records: RecordSummary[] = recordsQuery.data?.items || [];

  const handleExportCsv = () => {
    const header = [
      "id",
      "filename",
      "vendor",
      "invoice_number",
      "invoice_date",
      "currency",
      "subtotal",
      "tax",
      "total",
      "status",
    ].join(",");
    const rows = records.map((r) =>
      [
        r.id,
        r.filename,
        r.vendor,
        r.invoice_number,
        r.invoice_date,
        r.currency,
        r.subtotal,
        r.tax,
        r.total,
        r.status,
      ]
        .map(csvSafeCell)
        .join(",")
    );
    downloadTextFile(
      `auditflow-records-${new Date().toISOString().slice(0, 10)}.csv`,
      [header, ...rows].join("\n"),
      "text/csv;charset=utf-8"
    );
    setNotice(`Downloaded ${records.length} record(s) as formula-safe CSV.`);
  };

  const handleExportJson = () => {
    downloadTextFile(
      `auditflow-records-${new Date().toISOString().slice(0, 10)}.json`,
      JSON.stringify(
        {
          generated_at: new Date().toISOString(),
          record_count: records.length,
          records,
        },
        null,
        2
      ),
      "application/json"
    );
    setNotice(`Downloaded ${records.length} record(s) as JSON.`);
  };

  return (
    <div className="space-y-6">
      <div>
        <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
          Exports &amp; Evidence Packs
        </h1>
        <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
          Export verified invoice ledgers, spreadsheets, and audit-ready evidence packs.
          All text cells are formula-safe.
        </p>
      </div>

      {notice && (
        <div className="rounded-xl border border-emerald-200 bg-emerald-50 px-4 py-3 text-sm font-medium text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300">
          {notice}
        </div>
      )}

      {/* Bulk Export Cards */}
      <div className="grid gap-4 sm:grid-cols-2 lg:grid-cols-4">
        <button
          type="button"
          onClick={handleExportCsv}
          disabled={records.length === 0}
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-blue-600 disabled:opacity-50 dark:border-[#222733] dark:bg-[#12151C] dark:hover:border-blue-500"
        >
          <FileSpreadsheet className="h-6 w-6 text-emerald-600 dark:text-emerald-400" />
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Export CSV
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Spreadsheet-ready rows ({records.length})
          </div>
        </button>

        <button
          type="button"
          onClick={handleExportJson}
          disabled={records.length === 0}
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-blue-600 disabled:opacity-50 dark:border-[#222733] dark:bg-[#12151C] dark:hover:border-blue-500"
        >
          <Download className="h-6 w-6 text-blue-700 dark:text-blue-400" />
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Export JSON
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Structured ledger data ({records.length})
          </div>
        </button>

        <button
          type="button"
          onClick={() =>
            setNotice(
              "Multi-sheet Excel (.xlsx) downloads are coming soon — use Export CSV above for immediate spreadsheet use."
            )
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-blue-600 dark:border-[#222733] dark:bg-[#12151C] dark:hover:border-blue-500"
        >
          <FileSpreadsheet className="h-6 w-6 text-sky-600 dark:text-sky-400" />
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Excel Workbook (.xlsx)
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Sheets: Records, Flags, Decisions, Summary
          </div>
        </button>

        <button
          type="button"
          onClick={() =>
            setNotice(
              "Executive PDF report downloads are coming soon — CSV and JSON exports are ready above."
            )
          }
          className="flex flex-col items-start rounded-xl border border-slate-200 bg-white p-4 text-left shadow-sm transition hover:border-blue-600 dark:border-[#222733] dark:bg-[#12151C] dark:hover:border-blue-500"
        >
          <FileText className="h-6 w-6 text-rose-600 dark:text-rose-400" />
          <div className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
            Executive Report PDF
          </div>
          <div className="mt-1 text-xs text-slate-500 dark:text-slate-400">
            Summary metrics, charts, and review items
          </div>
        </button>
      </div>

      {/* Per-Record Evidence Packs */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#222733] dark:bg-[#12151C]">
        <div className="border-b border-slate-200 px-4 py-3 dark:border-[#222733]">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Per-Invoice Evidence Packs
          </h2>
        </div>
        {records.length === 0 ? (
          <div className="p-8 text-center text-sm text-slate-500 dark:text-slate-400">
            No invoices available to export yet.
          </div>
        ) : (
          <div className="divide-y divide-slate-200 dark:divide-slate-800">
            {records.map((rec) => (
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
                    {rec.total ? `${rec.currency || ""} ${rec.total}` : "—"}
                  </div>
                </div>
                <div className="flex items-center gap-3">
                  <StatusBadge status={rec.status} />
                  <button
                    type="button"
                    onClick={() =>
                      setNotice(
                        `PDF Evidence Pack for ${rec.filename} is coming soon.`
                      )
                    }
                    className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-medium text-slate-700 hover:border-blue-700 hover:text-blue-800 dark:border-[#262C3A] dark:bg-slate-800 dark:text-slate-200"
                  >
                    <FileText className="h-3.5 w-3.5" />
                    <span>Evidence PDF</span>
                  </button>
                </div>
              </div>
            ))}
          </div>
        )}
      </div>
    </div>
  );
}