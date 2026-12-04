import { useRef, useState } from "react";
import { Link, useSearchParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  FileImage,
  FileSpreadsheet,
  FileText,
  GitBranch,
  Layers,
  UploadCloud,
} from "lucide-react";
import {
  fetchBatchDetail,
  fetchRecords,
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
  { key: "needs_review", label: "Needs your review" },
  { key: "needs_review_note", label: "Needs attention" },
  { key: "blocked", label: "Blocked" },
  { key: "auto_approved", label: "Approved automatically" },
  { key: "approved", label: "Approved" },
  { key: "rejected", label: "Rejected" },
];

function formatBytes(bytes: number): string {
  if (bytes < 1024) return `${bytes} B`;
  if (bytes < 1024 * 1024) return `${(bytes / 1024).toFixed(1)} KB`;
  return `${(bytes / (1024 * 1024)).toFixed(2)} MB`;
}

function FileIcon({ type }: { type: string }) {
  if (type === "image") return <FileImage className="h-4 w-4 text-sky-500" />;
  if (type === "xlsx" || type === "csv") {
    return <FileSpreadsheet className="h-4 w-4 text-emerald-500" />;
  }
  return <FileText className="h-4 w-4 text-zinc-500 dark:text-zinc-400" />;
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
          `Uploaded "${files[0].name}" (Record ${res.record_id.slice(0, 8)}...). Processing started.`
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

  const records = recordsQuery.data?.items || [];
  const isReviewer = user.role === "reviewer" || user.role === "admin";

  return (
    <div className="space-y-6">
      <div className="flex flex-wrap items-center justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-zinc-900 dark:text-white">
            Inbox &amp; Upload
          </h1>
          <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
            Drop invoices below (single files or a multi-file batch) to start reading
            and checking.
          </p>
        </div>
      </div>

      {/* Limit Reached Banner */}
      {isLimitReached && (
        <div className="flex items-center gap-2 rounded-xl border border-rose-200 bg-rose-50 px-4 py-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300">
          <AlertCircle className="h-4 w-4 shrink-0" />
          <span>
            Free tier upload limit reached (3 / 3 upload actions used for this workspace). Contact the platform creator for unrestricted access.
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
            ? "border-zinc-900 bg-zinc-100 dark:border-zinc-400 dark:bg-zinc-900"
            : "border-zinc-300 bg-white dark:border-zinc-800 dark:bg-[#111113]"
        } ${isLimitReached ? "opacity-60" : ""}`}
      >
        <UploadCloud className="h-10 w-10 text-zinc-600 dark:text-zinc-400" />
        <h2 className="mt-3 text-base font-semibold text-zinc-900 dark:text-white">
          {uploading
            ? "Uploading files..."
            : "Drag and drop invoices here, or browse"}
        </h2>
        <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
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
          className="mt-4 rounded-lg bg-zinc-900 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-zinc-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-white dark:text-zinc-950 dark:hover:bg-zinc-200"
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
        <div className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
          <div className="flex flex-wrap items-center justify-between gap-2">
            <div className="flex items-center gap-2">
              <Layers className="h-4 w-4 text-zinc-700 dark:text-zinc-300" />
              <span className="text-sm font-semibold text-zinc-900 dark:text-white">
                Current Batch ({batchQuery.data.items.length} processed)
              </span>
            </div>
            <StatusBadge status={batchQuery.data.status} />
          </div>
          <div className="mt-3 grid grid-cols-2 gap-2 text-xs sm:grid-cols-4">
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-zinc-800 dark:bg-[#09090b]">
              <div className="text-zinc-500">Auto-approved</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-emerald-600">
                {batchQuery.data.counts.auto_approved || 0}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-zinc-800 dark:bg-[#09090b]">
              <div className="text-zinc-500">Needs review</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-rose-600">
                {(batchQuery.data.counts.needs_review || 0) +
                  (batchQuery.data.counts.needs_review_note || 0) +
                  (batchQuery.data.counts.blocked || 0)}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-zinc-800 dark:bg-[#09090b]">
              <div className="text-zinc-500">Approved</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-emerald-700 dark:text-emerald-400">
                {batchQuery.data.counts.approved || 0}
              </div>
            </div>
            <div className="rounded-lg border border-zinc-200 bg-zinc-50 p-2.5 dark:border-zinc-800 dark:bg-[#09090b]">
              <div className="text-zinc-500">In progress</div>
              <div className="mt-0.5 text-lg font-bold tabular-nums text-sky-600">
                {(batchQuery.data.counts.pending || 0) +
                  (batchQuery.data.counts.processing || 0)}
              </div>
            </div>
          </div>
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
                ? "bg-zinc-900 text-white dark:bg-white dark:text-zinc-950"
                : "border border-zinc-200 bg-white text-zinc-600 hover:bg-zinc-100 dark:border-zinc-800 dark:bg-[#111113] dark:text-zinc-400 dark:hover:bg-zinc-900"
            }`}
          >
            {tab.label}
          </button>
        ))}
      </div>

      {/* Document Table */}
      <div className="overflow-hidden rounded-xl border border-zinc-200/90 bg-white shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
        {recordsQuery.isLoading ? (
          <div className="space-y-3 p-6">
            {[1, 2, 3].map((n) => (
              <div
                key={n}
                className="h-12 animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-900"
              />
            ))}
          </div>
        ) : recordsQuery.isError ? (
          <div className="p-8 text-center">
            <AlertCircle className="mx-auto h-8 w-8 text-rose-500" />
            <p className="mt-2 text-sm font-semibold text-zinc-900 dark:text-white">
              {(recordsQuery.error as Error).message}
            </p>
            <button
              type="button"
              onClick={() => recordsQuery.refetch()}
              className="mt-3 rounded-lg bg-zinc-900 px-4 py-1.5 text-xs font-semibold text-white dark:bg-white dark:text-zinc-950"
            >
              Retry
            </button>
          </div>
        ) : records.length === 0 ? (
          <div className="p-12 text-center">
            <FileText className="mx-auto h-10 w-10 text-zinc-300 dark:text-zinc-700" />
            <h3 className="mt-3 text-sm font-semibold text-zinc-900 dark:text-white">
              No invoices found
            </h3>
            <p className="mt-1 text-xs text-zinc-500 dark:text-zinc-400">
              {searchQuery
                ? `No documents match "${searchQuery}". Clear your search or upload a new file.`
                : "Drop an invoice file above to get started."}
            </p>
          </div>
        ) : (
          <div className="overflow-x-auto">
            <table className="w-full text-left text-sm">
              <thead className="border-b border-zinc-200 bg-zinc-50 text-xs uppercase text-zinc-500 dark:border-zinc-800 dark:bg-[#09090b] dark:text-zinc-400">
                <tr>
                  <th className="px-4 py-3 font-medium">Document</th>
                  <th className="px-4 py-3 font-medium">Vendor</th>
                  <th className="px-4 py-3 font-medium">Invoice #</th>
                  <th className="px-4 py-3 text-right font-medium">Total</th>
                  <th className="px-4 py-3 font-medium">Status</th>
                  <th className="px-4 py-3 text-right font-medium">Action</th>
                </tr>
              </thead>
              <tbody className="divide-y divide-zinc-200 dark:divide-zinc-800">
                {records.map((rec) => (
                  <tr
                    key={rec.id}
                    className="hover:bg-zinc-50/80 dark:hover:bg-zinc-900/50"
                  >
                    <td className="px-4 py-3">
                      <div className="flex items-center gap-2.5">
                        <FileIcon type={rec.file_type} />
                        <div>
                          <div className="font-medium text-zinc-900 dark:text-white">
                            {rec.filename}
                          </div>
                          <div className="text-xs text-zinc-500">
                            {rec.file_type.toUpperCase()} •{" "}
                            {formatBytes(rec.size_bytes)}
                          </div>
                        </div>
                      </div>
                    </td>
                    <td className="px-4 py-3 text-zinc-700 dark:text-zinc-300">
                      {rec.vendor || "—"}
                    </td>
                    <td className="px-4 py-3 font-mono text-xs text-zinc-600 dark:text-zinc-400">
                      {rec.invoice_number || "—"}
                    </td>
                    <td className="px-4 py-3 text-right font-medium tabular-nums text-zinc-900 dark:text-white">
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
                            className="rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-semibold text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
                          >
                            Review
                          </Link>
                        ) : (
                          <Link
                            to={`/pipeline/${rec.id}`}
                            className="inline-flex items-center gap-1 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-semibold text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200"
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