import { useEffect, useState } from "react";
import {
  AlertCircle,
  FileText,
  Maximize2,
  RotateCw,
  ZoomIn,
  ZoomOut,
} from "lucide-react";
import { fetchRecordDocumentUrl } from "../api/client";

interface DocumentViewerProps {
  recordId: string;
  filename: string;
  fileType: string;
}

export function DocumentViewer({
  recordId,
  filename,
  fileType,
}: DocumentViewerProps) {
  const [docUrl, setDocUrl] = useState<string | null>(null);
  const [mimeType, setMimeType] = useState<string>("");
  const [textContent, setTextContent] = useState<string | undefined>(undefined);
  const [loading, setLoading] = useState<boolean>(true);
  const [error, setError] = useState<string | null>(null);
  const [zoom, setZoom] = useState<number>(100);
  const [rotation, setRotation] = useState<number>(0);
  const [fitMode, setFitMode] = useState<boolean>(true);
  const [fitTick, setFitTick] = useState<number>(0);

  useEffect(() => {
    let active = true;
    let createdUrl: string | null = null;

    setLoading(true);
    setError(null);
    setZoom(100);
    setRotation(0);
    setFitMode(true);

    fetchRecordDocumentUrl(recordId)
      .then((res) => {
        if (!active) {
          URL.revokeObjectURL(res.url);
          return;
        }
        createdUrl = res.url;
        setDocUrl(res.url);
        setMimeType(res.mimeType);
        setTextContent(res.textContent);
        setLoading(false);
      })
      .catch((err: Error) => {
        if (!active) return;
        setError(err.message || "Could not load document preview.");
        setLoading(false);
      });

    return () => {
      active = false;
      if (createdUrl) {
        URL.revokeObjectURL(createdUrl);
      }
    };
  }, [recordId]);

  const isPdf = mimeType.includes("pdf") || fileType === "pdf";
  const isImage = mimeType.startsWith("image/") || fileType === "image";

  const handleZoomOut = () => {
    setFitMode(false);
    setZoom((z) => Math.max(50, z - 20));
  };

  const handleZoomIn = () => {
    setFitMode(false);
    setZoom((z) => Math.min(240, z + 20));
  };

  const handleFitReset = () => {
    setZoom(100);
    setRotation(0);
    setFitMode(true);
    setFitTick((t) => t + 1);
  };

  const pdfSrc = docUrl
    ? fitMode
      ? `${docUrl}#view=FitH`
      : `${docUrl}#zoom=${zoom}`
    : undefined;

  return (
    <div className="flex h-full flex-col overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
      {/* Toolbar */}
      <div className="flex flex-wrap items-center justify-between gap-2 border-b border-slate-200 bg-slate-50 px-4 py-2.5 dark:border-slate-800 dark:bg-slate-950/60">
        <div className="flex min-w-0 items-center gap-2">
          <FileText className="h-4 w-4 shrink-0 text-teal-700 dark:text-teal-400" />
          <span className="truncate text-sm font-medium text-slate-800 dark:text-slate-200">
            {filename}
          </span>
        </div>

        <div className="flex items-center gap-1">
          <button
            type="button"
            onClick={handleZoomOut}
            title="Zoom out"
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <ZoomOut className="h-4 w-4" />
          </button>
          <span className="min-w-[3rem] text-center text-xs font-medium tabular-nums text-slate-600 dark:text-slate-300">
            {fitMode ? "Fit" : `${zoom}%`}
          </span>
          <button
            type="button"
            onClick={handleZoomIn}
            title="Zoom in"
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <ZoomIn className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={() => setRotation((r) => (r + 90) % 360)}
            title="Rotate 90 degrees"
            className="rounded-md p-1.5 text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <RotateCw className="h-4 w-4" />
          </button>
          <button
            type="button"
            onClick={handleFitReset}
            title="Fit to frame & reset rotation"
            className={`rounded-md px-2 py-1 text-xs font-medium transition ${
              fitMode && rotation === 0
                ? "bg-teal-50 text-teal-800 dark:bg-teal-950/60 dark:text-teal-300"
                : "text-slate-600 hover:bg-slate-200 dark:text-slate-300 dark:hover:bg-slate-800"
            }`}
          >
            <span className="inline-flex items-center gap-1">
              <Maximize2 className="h-3.5 w-3.5" />
              Fit
            </span>
          </button>
        </div>
      </div>

      {/* Viewer Canvas */}
      <div className="relative flex-1 overflow-auto bg-slate-100 p-4 dark:bg-slate-950">
        {loading && (
          <div className="flex h-96 flex-col items-center justify-center gap-3">
            <div className="h-64 w-3/4 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
            <span className="text-xs text-slate-500">Loading document preview...</span>
          </div>
        )}

        {!loading && error && (
          <div className="flex h-80 flex-col items-center justify-center gap-2 rounded-lg border border-dashed border-slate-300 p-6 text-center dark:border-slate-700">
            <AlertCircle className="h-8 w-8 text-amber-500" />
            <p className="text-sm font-medium text-slate-800 dark:text-slate-200">
              Preview unavailable
            </p>
            <p className="max-w-sm text-xs text-slate-500 dark:text-slate-400">
              {error} You can still review the extracted fields on the right.
            </p>
          </div>
        )}

        {!loading && !error && pdfSrc && isPdf && (
          <div
            className="mx-auto h-[650px] overflow-hidden rounded-lg border border-slate-200 bg-white shadow-sm dark:border-slate-800"
            style={{
              width: fitMode ? "100%" : `${zoom}%`,
              transform: `rotate(${rotation}deg)`,
              transformOrigin: "center center",
            }}
          >
            <iframe
              key={`${recordId}-${fitMode}-${zoom}-${fitTick}`}
              src={pdfSrc}
              title={filename}
              className="h-full w-full"
            />
          </div>
        )}

        {!loading && !error && docUrl && isImage && (
          <div className="flex min-h-[420px] items-center justify-center">
            <img
              src={docUrl}
              alt={filename}
              className={`rounded-lg border border-slate-200 bg-white shadow-sm transition-transform dark:border-slate-800 ${
                fitMode ? "max-h-[620px] max-w-full object-contain" : "max-w-none"
              }`}
              style={{
                width: fitMode ? undefined : `${zoom}%`,
                transform: `rotate(${rotation}deg)`,
              }}
            />
          </div>
        )}

        {!loading && !error && !isPdf && !isImage && (
          <div
            className="mx-auto rounded-lg border border-slate-200 bg-white p-5 font-mono text-xs leading-relaxed text-slate-800 shadow-sm dark:border-slate-800 dark:bg-slate-900 dark:text-slate-200"
            style={{
              fontSize: `${Math.max(10, Math.round((12 * zoom) / 100))}px`,
              transform: `rotate(${rotation}deg)`,
            }}
          >
            {textContent ? (
              <pre className="whitespace-pre-wrap break-words">{textContent}</pre>
            ) : (
              <div className="py-12 text-center font-sans text-sm text-slate-500">
                Spreadsheet or Word document ({filename}). Review the parsed fields on the right.
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}