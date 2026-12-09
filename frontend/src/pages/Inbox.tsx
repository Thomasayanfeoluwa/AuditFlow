import { useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  Download,
  FileImage,
  FileSpreadsheet,
  FileText,
  GitBranch,
  Layers,
  Loader2,
  UploadCloud,
} from "lucide-react";
import {
  downloadBatchExport,
  fetchBatchDetail,
  fetchRecords,
  triggerBlobDownload,
  uploadBatch,
  uploadSingleFile,
  User,
} from "../api/client";
import { StatusBadge } from "../components/StatusBadge";

interface InboxProps {
  user: User;
  onRefreshUser?: () => Promise<void>;
}

const STATUS_TABS = [
  { key: "", label: "All" },
  { key: "needs_review", label: "Needs review" },
  { key: "needs_review_note", label: "Needs attention" },
  { key: "blocked", label: "Blocked" },
  { key: "auto_approved", label: "Auto-approved" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function FileIcon({ type }: { type: string }) {
  if (type === "image") return <FileImage className="h-4 w-4 text-sky-600 dark:text-sky-400" />;
  if (type === "xlsx" || type === "csv") {
    return <FileSpreadsheet className="h-4 w-4 text-emerald-600 dark:text-emerald-400" />;
  }
  return <FileText className="h-4 w-4 text-slate-500 dark:text-slate-400" />;
}

export function Inbox({ user, onRefreshUser }: InboxProps) {
  const [searchParams] = useSearchParams();
  const searchQuery = searchParams.get("search") || "";
  const queryClient = useQueryClient();
  const fileInputRef = useRef<HTMLInputElement>(null);

  const [statusFilter, setStatusFilter] = useState("");
  const [dragOver, setDragOver] = useState(false);
  const [uploading, setUploading] = useState(false);
  const [uploadError, setUploadError] = useState<string | null>(null);
  const [uploadNotice, setUploadNotice] = useState<string | null>(null);
  const [activeBatchId, setActiveBatchId] = useState<string | null>(null);
  const [exportingBatchFmt, setExportingBatchFmt] = useState<string | null>(null);

  const isLimitReached =
    !user.usage?.is_unrestricted &&
    !user.is_creator &&
    (user.usage?.remaining ?? 1) <= 0;

  const recordsQuery = useQuery({
    queryKey: ["records", statusFilter, searchQuery],
    queryFn: () =>
      fetchRecords({
        status_filter: statusFilter || undefined,
        search: searchQuery || undefined,
        limit: 100,
      }),
    refetchInterval: (query) => {
      const items = query.state.data?.items || [];
      const anyActive = items.some(
        (r) => r.status === "pending" || r.status === "processing"
      );
      return anyActive ? 2500 : false;
    },
  });

  const batchQuery = useQuery({
    queryKey: ["batch", activeBatchId],
    queryFn: () => fetchBatchDetail(activeBatchId!),
    enabled: Boolean(activeBatchId),
    refetchInterval: (query) =>
      query.state.data?.status === "completed" ? false : 2500,
  });

  const handleFiles = async (fileList: FileList | null) => {
    if (!fileList || fileList.length === 0 || isLimitReached) return;
    const files = Array.from(fileList);

    setUploading(true);
    setUploadError(null);
    setUploadNotice(null);

    try {
      if (files.length === 1) {
        const res = await uploadSingleFile(files[0]);
        setActiveBatchId(null);
        setUploadNotice(
          `Uploaded "${files[0].name}" (Ref ${res.record_id.slice(0, 8)}). Verification started.`
        );
      } else {
        const res = await uploadBatch(files);
        setActiveBatchId(res.batch_id);
        const msg = `Batch uploaded: ${res.accepted_count} accepted${
          res.rejected_count > 0 ? `, ${res.rejected_count} skipped` : ""
        }.`;
        setUploadNotice(msg);
      }
      await queryClient.invalidateQueries({ queryKey: ["records"] });
      if (onRefreshUser) await onRefreshUser();
    } catch (err) {
      setUploadError(
        err instanceof Error ? err.message : "Upload failed. Please try again."
      );
    } finally {
      setUploading(false);
      if (fileInputRef.current) fileInputRef.current.value = "";
    }
  };

  const handleBatchExport = async (fmt: "csv" | "xlsx" | "json") => {
    if (!batchQuery.data?.id) return;
    setExportingBatchFmt(fmt);
    setUploadError(null);
    try {
      const { blob, filename } = await downloadBatchExport(batchQuery.data.id, fmt);
      triggerBlobDownload(blob, filename);
      setUploadNotice(`Exported approved batch records (${filename}).`);
    } catch (err) {
      setUploadError(err instanceof Error ? err.message : "Batch export failed.");
    } finally {
      setExportingBatchFmt(null);
    }
  };

  const records = recordsQuery.data?.items || [];
  const isReviewer = user.role === "reviewer" || user.role === "admin";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Bills &amp; Document Inbox
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Upload single supplier invoices or multi-file batches for automated reading and ledger checks.
          </p>
        </div>
      </div>

      {/* Limit Reached Banner */}
      {isLimitReached && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>
            Workspace document allowance reached ({user.usage?.usage_limit ?? 3} /{" "}
            {user.usage?.usage_limit ?? 3}). Contact your administrator to expand workspace capacity.
          </span>
        </div>
      )}

      {/* Drag-and-Drop Zone */}
      <div
        onDragOver={(e) => {
          e.preventDefault();
          if (!isLimitReached) setDragOver(true);
        }}
        onDragLeave={() => setDragOver(false)}
        onDrop={(e) => {
          e.preventDefault();
          setDragOver(false);
          handleFiles(e.dataTransfer.files);
        }}
        className={`flex flex-col items-center justify-center rounded-2xl border-2 border-dashed p-8 text-center transition-colors ${
          dragOver
            ? "border-blue-700 bg-blue-50/70 dark:border-blue-500 dark:bg-blue-950/30"
            : "border-slate-300 bg-white dark:border-[#1E3352] dark:bg-[#0B192E]"
        } ${isLimitReached ? "opacity-60" : ""}`}
      >
        <div className="flex h-12 w-12 items-center justify-center rounded-full bg-blue-50 text-blue-700 dark:bg-blue-950/60 dark:text-blue-400">
          <UploadCloud className="h-6 w-6" />
        </div>
        <h2 className="mt-3 text-base font-semibold text-slate-900 dark:text-white">
          {uploading
            ? "Uploading files..."
            : "Drag and drop invoices here, or browse"}
        </h2>
        <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
          Supports PDF, PNG/JPG photos, Word (.docx), Excel (.xlsx), CSV, and TXT
          (up to 25 MB per file, max 100 PDF pages)
        </p>

        <input
          ref={fileInputRef}
          type="file"
          multiple
          disabled={isLimitReached}
          onChange={(e) => handleFiles(e.target.files)}
          className="hidden"
          aria-label="Choose invoice files"
        />
        <button
          type="button"
          disabled={uploading || isLimitReached}
          onClick={() => fileInputRef.current?.click()}
          className="mt-4 rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
        >
          {uploading ? "Uploading..." : "Select Files"}
        </button>

        {uploadNotice && (
          <p className="mt-3 text-xs font-medium text-emerald-700 dark:text-emerald-400">
            {uploadNotice}
          </p>
        )}
        {uploadError && (
          <div className="mt-3 inline-flex items-center gap-1.5 rounded-lg bg-rose-50 px-3 py-1.5 text-xs font-medium text-rose-700 dark:bg-rose-950/50 dark:text-rose-300">
            <AlertCircle className="h-4 w-4" />
            <span>{uploadError}</span>
          </div>
        )}
      </div>

      {/* Active Batch Summary Card */}
      {batchQuery.data && (
        <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-blue-700 dark:text-blue-400" />
              <span className="text-sm font-semibold text-slate-900 dark:text-white">
                Current Batch ({batchQuery.data.items.length} processed)
              </span>
            </div>
            <StatusBadge status={batchQuery.data.status} />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
              <div className="text-slate-500">Auto-approved</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-emerald-600">
                {batchQuery.data.counts.auto_approved || 0}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
              <div className="text-slate-500">Needs review</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-rose-600">
                {(batchQuery.data.counts.needs_review || 0) +
                  (batchQuery.data.counts.needs_review_note || 0) +
                  (batchQuery.data.counts.blocked || 0)}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
              <div className="text-slate-500">Approved</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                {batchQuery.data.counts.approved || 0}
              </div>
            </div>
            <div className="rounded-lg border border-slate-200 bg-slate-50 p-2.5 dark:border-[#1E3352] dark:bg-[#071324]/60">
              <div className="text-slate-500">In progress</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-sky-600">
                {(batchQuery.data.counts.pending || 0) +
                  (batchQuery.data.counts.processing || 0)}
              </div>
            </div>
          </div>
          {user.role !== "uploader" &&
            (batchQuery.data.counts.approved || 0) +
              (batchQuery.data.counts.auto_approved || 0) >
              0 && (
              <div className="mt-3 flex flex-wrap items-center justify-between gap-2 border-t border-slate-200 pt-3 text-xs dark:border-[#1E3352]">
                <span className="font-medium text-slate-600 dark:text-slate-400">
                  Export approved records in this batch:
                </span>
                <div className="flex flex-wrap items-center gap-2">
                  {(["csv", "xlsx", "json"] as const).map((fmt) => (
                    <button
                      key={fmt}
                      type="button"
                      disabled={exportingBatchFmt !== null}
                      onClick={() => handleBatchExport(fmt)}
                      className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-2.5 py-1 font-semibold uppercase text-slate-700 hover:border-blue-600 hover:text-blue-700 disabled:opacity-50 dark:border-[#1E3352] dark:bg-[#10223D] dark:text-slate-200"
                    >
                      {exportingBatchFmt === fmt ? (
                        <Loader2 className="h-3 w-3 animate-spin" />
                      ) : (
                        <Download className="h-3 w-3" />
                      )}
                      <span>{fmt}</span>
                    </button>
                  ))}
                </div>
              </div>
            )}
        </div>
      )}

      {/* Status Filter Tabs */}
      <div className="flex flex-wrap items-center gap-1.5">
        {STATUS_TABS.map((tab) => (
          <button
            key={tab.key}
            type="button"
            onClick={() => setStatusFilter(tab.key)}
            className={`rounded-full px-3 py-1.5 text-xs font-medium transition-colors ${
              statusFilter === tab.key
                ? "bg-blue-700 text-white shadow-sm dark:bg-blue-600"
                : "border border-slate-200 bg-white text-slate-600 hover:bg-slate-100 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Document Table */}
      <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        {recordsQuery.isLoading ? (
          <div className="space-y-3 p-6">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="h-12 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800"
              />
            ))}
          </div>
        ) : recordsQuery.isError ? (
          <div className="p-8 text-center">
            <AlertCircle className="mx-auto h-8 w-8 text-rose-500" />
            <p className="mt-2 text-sm font-semibold text-slate-900 dark:text-white">
              {(recordsQuery.error as Error).message}
            </p>
            <button
              type="button"
              onClick={() => recordsQuery.refetch()}
              className="mt-3 rounded-lg bg-blue-700 px-4 py-1.5 text-xs font-semibold text-white dark:bg-blue-600"
            >
              Retry
            </button>
          </div>
        ) : records.length === 0 ? (
          <div className="p-12 text-center">
            <FileText className="mx-auto h-10 w-10 text-slate-300 dark:text-slate-700" />
            <h3 className="mt-3 text-sm font-semibold text-slate-900 dark:text-white">
              No invoices found
            </h3>
            <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
              {searchQuery
                ? `No documents match "${searchQuery}". Clear your search or upload a new file.`
                : "Drop an invoice file above to get started."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-slate-200 bg-slate-50 text-xs uppercase text-slate-500 dark:border-[#1E3352] dark:bg-[#071324]/60 dark:text-slate-400">
                <tr>
                  <th className="px-4 py-3 font-semibold">Document</th>
                  <th className="px-4 py-3 font-semibold">Supplier</th>
                  <th className="px-4 py-3 font-semibold">Invoice #</th>
                  <th className="px-4 py-3 text-right font-semibold">Total</th>
                  <th className="px-4 py-3 font-semibold">Status</th>
                  <th className="px-4 py-3 text-right font-semibold">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-slate-200 dark:divide-slate-800">
                {records.map((rec) => (
                  <tr
                    key={rec.id}
                    className="hover:bg-slate-50/90 dark:hover:bg-slate-800/40"
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <FileIcon type={rec.file_type} />
                        <div>
                          <div className="font-medium text-slate-900 dark:text-white">
                            {rec.filename}
                          </div>
                          <div className="text-xs text-slate-500">
                            {rec.file_type.toUpperCase()} •{" "}
                            {formatBytes(rec.size_bytes)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-slate-700 dark:text-slate-300">
                      {rec.vendor || "—"}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-slate-600 dark:text-slate-400">
                      {rec.invoice_number || "—"}
                    </td>
                    <td className="px-4 py-3 text-right font-semibold tabular-nums text-slate-900 dark:text-white">
                      {rec.total ? `${rec.currency || ""} ${rec.total}` : "—"}
                    </td>
                    <td className="px-4 py-3">
                      <StatusBadge status={rec.status} />
                    </td>
                    <td className="px-4 py-3 text-right">
                      <div className="inline-flex items-center gap-2">
                        {isReviewer ? (
                          <Link
                            to={`/review/${rec.id}`}
                            className="rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-blue-700 hover:text-blue-800 dark:border-[#1E3352] dark:bg-slate-800 dark:text-slate-200 dark:hover:border-blue-500"
                          >
                            Review
                          </Link>
                        ) : (
                          <Link
                            to={`/pipeline/${rec.id}`}
                            className="inline-flex items-center gap-1 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:border-blue-700 hover:text-blue-800 dark:border-[#1E3352] dark:bg-slate-800 dark:text-slate-200"
                          >
                            <GitBranch className="h-3.5 w-3.5" />
                            Track
                          </Link>
                        )}
                      </div>
                    </td>
                  </tr>
                ))}
              </tbody>
            </table>
          </div>
        )}
      </div>
    </div>
  );
}