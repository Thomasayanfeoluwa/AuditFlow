import { useEffect, useMemo, useState } from "react";
import { Link, useNavigate, useParams } from "react-router-dom";
import { useQuery, useQueryClient } from "@tanstack/react-query";
import {
  AlertCircle,
  AlertOctagon,
  AlertTriangle,
  Bot,
  CheckCircle2,
  ChevronLeft,
  ChevronRight,
  FileText,
  GitBranch,
  History,
  Loader2,
  MessageSquare,
  Send,
  UploadCloud,
  X,
} from "lucide-react";
import {
  downloadRecordPdf,
  fetchRecordDetail,
  fetchRecordEvents,
  fetchRecordPending,
  fetchRecords,
  pushRecordToAirtable,
  pushRecordToFreshBooks,
  pushRecordToQuickBooks,
  pushRecordToNotion,
  pushRecordToXero,
  pushRecordToZohoBooks,
  submitDecision,
  submitInvestigatorAnswer,
  triggerBlobDownload,
  User,
} from "../api/client";
import { DecisionBar } from "../components/DecisionBar";
import { DocumentViewer } from "../components/DocumentViewer";
import { FieldEditor, InvoiceFormValues } from "../components/FieldEditor";
import { StatusBadge } from "../components/StatusBadge";
import {
  formatAuditSummary,
  formatEventLabel,
  formatToolStep,
} from "../utils/formatters";

interface ReviewProps {
  user: User;
}

type TabKey = "details" | "pipeline" | "audit";

function toFormValues(
  detail?: {
    vendor?: string | null;
    invoice_number?: string | null;
    invoice_date?: string | null;
    currency?: string | null;
    subtotal?: string | null;
    tax?: string | null;
    total?: string | null;
  } | null
): InvoiceFormValues {
  return {
    vendor: detail?.vendor || "",
    invoice_number: detail?.invoice_number || "",
    invoice_date: detail?.invoice_date || "",
    currency: detail?.currency || "",
    subtotal: detail?.subtotal || "",
    tax: detail?.tax || "",
    total: detail?.total || "",
  };
}

export function Review({ user }: ReviewProps) {
  const { recordId } = useParams<{ recordId?: string }>();
  const navigate = useNavigate();
  const queryClient = useQueryClient();

  const [activeTab, setActiveTab] = useState<TabKey>("details");
  const [formValues, setFormValues] = useState<InvoiceFormValues>(() =>
    toFormValues(null)
  );
  const [initialValues, setInitialValues] = useState<InvoiceFormValues>(() =>
    toFormValues(null)
  );
  const [answerText, setAnswerText] = useState("");
  const [submitting, setSubmitting] = useState(false);
  const [pushingXero, setPushingXero] = useState(false);
  const [pushingQB, setPushingQB] = useState(false);
  const [pushingDestination, setPushingDestination] = useState<
    "notion" | "airtable" | "zoho_books" | "freshbooks" | null
  >(null);
  const [exportingPdf, setExportingPdf] = useState(false);
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  const queueQuery = useQuery({
    queryKey: ["review-queue"],
    queryFn: () => fetchRecords({ limit: 100 }),
  });

  const queueItems = useMemo(() => {
    const all = queueQuery.data?.items || [];
    const needsAttention = all.filter((r) =>
      ["needs_review", "needs_review_note", "blocked"].includes(r.status)
    );
    return needsAttention.length > 0 ? needsAttention : all;
  }, [queueQuery.data]);

  const activeId = recordId || queueItems[0]?.id;

  const currentIdx = useMemo(
    () => queueItems.findIndex((item) => item.id === activeId),
    [queueItems, activeId]
  );
  const prevId = currentIdx > 0 ? queueItems[currentIdx - 1]?.id : undefined;
  const nextId =
    currentIdx >= 0 && currentIdx < queueItems.length - 1
      ? queueItems[currentIdx + 1]?.id
      : undefined;

  const detailQuery = useQuery({
    queryKey: ["record", activeId],
    queryFn: () => fetchRecordDetail(activeId!),
    enabled: Boolean(activeId),
    refetchInterval: (query) => {
      const st = query.state.data?.status;
      return st === "pending" || st === "processing" ? 2000 : false;
    },
  });

  const detailStatus = detailQuery.data?.status;
  const isDetailProcessing =
    detailStatus === "pending" || detailStatus === "processing";

  const pendingQuery = useQuery({
    queryKey: ["record-pending", activeId],
    queryFn: () => fetchRecordPending(activeId!),
    enabled: Boolean(activeId) && !isDetailProcessing,
  });

  const eventsQuery = useQuery({
    queryKey: ["record-events", activeId],
    queryFn: () => fetchRecordEvents(activeId!),
    enabled: Boolean(activeId) && activeTab === "pipeline",
  });

  useEffect(() => {
    if (detailQuery.data) {
      const vals = toFormValues(detailQuery.data);
      setFormValues(vals);
      setInitialValues(vals);
    }
  }, [detailQuery.data]);

  useEffect(() => {
    setFeedback(null);
  }, [activeId]);

  useEffect(() => {
    if (!feedback) return;
    const ms = feedback.type === "error" ? 10000 : 6000;
    const timer = window.setTimeout(() => setFeedback(null), ms);
    return () => window.clearTimeout(timer);
  }, [feedback]);

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT" ||
        target?.isContentEditable;
      if (isInput) return;

      const k = e.key.toLowerCase();
      if (k === "j" && nextId) {
        e.preventDefault();
        navigate(`/review/${nextId}`);
      } else if (k === "k" && prevId) {
        e.preventDefault();
        navigate(`/review/${prevId}`);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [navigate, nextId, prevId]);

  const edits = useMemo(() => {
    const diff: Record<string, string> = {};
    (Object.keys(formValues) as Array<keyof InvoiceFormValues>).forEach((k) => {
      if (formValues[k] !== initialValues[k]) {
        diff[k] = formValues[k];
      }
    });
    return diff;
  }, [formValues, initialValues]);

  const hasEdits = Object.keys(edits).length > 0;

  const refreshAll = async () => {
    await Promise.all([
      queryClient.invalidateQueries({ queryKey: ["record", activeId] }),
      queryClient.invalidateQueries({ queryKey: ["record-pending", activeId] }),
      queryClient.invalidateQueries({ queryKey: ["review-queue"] }),
      queryClient.invalidateQueries({ queryKey: ["records"] }),
      queryClient.invalidateQueries({ queryKey: ["connector-logs"] }),
    ]);
  };

  const handleDecision = async (
    action: "approve" | "reject" | "modify",
    reason?: string,
    instruction?: string,
    instructionMode?: "note" | "research"
  ) => {
    if (!activeId || !detailQuery.data) return;
    setSubmitting(true);
    setFeedback(null);

    try {
      const version =
        pendingQuery.data?.record_version ?? detailQuery.data.version;
      await submitDecision(activeId, {
        action,
        record_version: version,
        decision_key: crypto.randomUUID(),
        reason: reason || undefined,
        instruction: instruction || undefined,
        instruction_mode:
          action === "modify" && instruction
            ? instructionMode || "note"
            : undefined,
        edits: hasEdits ? edits : undefined,
      });
      await refreshAll();
      const labels = {
        approve: "Invoice approved and saved.",
        modify: "Changes submitted. Checks updated.",
        reject: "Invoice rejected and logged.",
      };
      setFeedback({ type: "success", text: labels[action] });
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Could not submit decision.";
      if (msg.toLowerCase().includes("version")) {
        await refreshAll();
      }
      setFeedback({ type: "error", text: msg });
    } finally {
      setSubmitting(false);
    }
  };

  const handleAnswerSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (!activeId || !answerText.trim()) return;
    setSubmitting(true);
    setFeedback(null);
    try {
      await submitInvestigatorAnswer(activeId, answerText.trim());
      setAnswerText("");
      await refreshAll();
      setFeedback({
        type: "success",
        text: "Answer submitted. Verification check completed.",
      });
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Failed to send answer.",
      });
    } finally {
      setSubmitting(false);
    }
  };

  const handlePushXero = async () => {
    if (!activeId) return;
    setPushingXero(true);
    setFeedback(null);
    try {
      const res = await pushRecordToXero(activeId);
      await refreshAll();
      if (!res.ok) {
        setFeedback({
          type: "error",
          text: res.error_message || "Xero push failed.",
        });
      } else if (res.status === "skipped") {
        setFeedback({
          type: "success",
          text: "This invoice was already pushed to Xero (skipped duplicate).",
        });
      } else if (res.detail?.needs_attention) {
        setFeedback({
          type: "error",
          text: `Draft bill created in Xero (${res.external_id || ""}), but Xero total (${String(res.detail.xero_total)}) differs from ours (${String(res.detail.our_total)}) — needs attention.`,
        });
      } else {
        setFeedback({
          type: "success",
          text: `Draft bill pushed to Xero (ID: ${res.external_id || "created"}) with matching total.`,
        });
      }
    } catch (err) {
      setFeedback({
        type: "error",
        text: err instanceof Error ? err.message : "Xero push failed.",
      });
    } finally {
      setPushingXero(false);
    }
  };

  const handlePushQuickBooks = async () => {
  if (!activeId) return;
  setPushingQB(true);
  setFeedback(null);
  try {
    const res = await pushRecordToQuickBooks(activeId);
    await refreshAll();
    if (!res.ok) {
      setFeedback({
        type: "error",
        text: res.error_message || "QuickBooks push failed.",
      });
    } else if (res.status === "skipped") {
      setFeedback({
        type: "success",
        text: "This invoice was already pushed to QuickBooks (skipped duplicate).",
      });
    } else if (res.detail?.needs_attention) {
      setFeedback({
        type: "error",
        text: `Draft bill created in QuickBooks (${res.external_id || ""}), but total (${String(res.detail.quickbooks_total)}) differs from ours (${String(res.detail.our_total)}) — needs attention.`,
      });
    } else {
      setFeedback({
        type: "success",
        text: `Draft bill pushed to QuickBooks (ID: ${res.external_id || "created"}) with matching total.`,
      });
    }
  } catch (err) {
    setFeedback({
      type: "error",
      text: err instanceof Error ? err.message : "QuickBooks push failed.",
    });
  } finally {
    setPushingQB(false);
  }
};

const handlePushDestination = async (
  destination: "notion" | "airtable" | "zoho_books" | "freshbooks"
) => {
  if (!activeId) return;
  const labelMap = {
    notion: "Notion",
    airtable: "Airtable",
    zoho_books: "Zoho Books",
    freshbooks: "FreshBooks",
  };
  const label = labelMap[destination];
  setPushingDestination(destination);
  setFeedback(null);
  try {
    const push =
      destination === "notion"
        ? pushRecordToNotion
        : destination === "airtable"
          ? pushRecordToAirtable
          : destination === "zoho_books"
            ? pushRecordToZohoBooks
            : pushRecordToFreshBooks;
    const res = await push(activeId);
    await refreshAll();
    if (!res.ok) {
      const reason = res.error_message || `${label} delivery failed.`;
      setFeedback({
        type: "error",
        text: `${label} failed: ${reason} Check Settings → Connectors if not connected.`,
      });
    } else if (res.status === "skipped") {
      setFeedback({
        type: "success",
        text: `This invoice was already sent to ${label} (skipped duplicate).`,
      });
    } else {
      setFeedback({
        type: "success",
        text: res.external_id
          ? `Sent to ${label} (ID: ${res.external_id}).`
          : `Sent to ${label} successfully.`,
      });
    }
  } catch (err) {
    const reason =
      err instanceof Error ? err.message : `${label} delivery failed.`;
    setFeedback({
      type: "error",
      text: `${label} failed: ${reason} Check Settings → Connectors if not connected.`,
    });
  } finally {
    setPushingDestination(null);
  }
};

const handleDownloadPdf = async () => {
  if (!activeId) return;
  setExportingPdf(true);
  setFeedback(null);
  try {
    const { blob, filename } = await downloadRecordPdf(activeId);
    triggerBlobDownload(blob, filename);
    setFeedback({
      type: "success",
      text: `Downloaded Evidence Pack (${filename}).`,
    });
  } catch (err) {
    setFeedback({
      type: "error",
      text: err instanceof Error ? err.message : "Evidence PDF export failed.",
    });
  } finally {
    setExportingPdf(false);
  }
};
  
  if (queueQuery.isLoading) {
    return (
      <div className="space-y-4">
        <div className="h-10 w-64 animate-pulse rounded-lg bg-slate-200 dark:bg-slate-800" />
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="h-[520px] animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
          <div className="h-[520px] animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
        </div>
      </div>
    );
  }

  if (!activeId) {
    return (
      <div className="rounded-2xl border border-slate-200 bg-white p-12 text-center shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-600 dark:text-emerald-400" />
        <h2 className="mt-3 text-lg font-semibold text-slate-900 dark:text-white">
          No invoices waiting in the review queue
        </h2>
        <p className="mt-1 text-sm text-slate-500 dark:text-slate-400">
          Upload a document in the Inbox to start reviewing.
        </p>
        <Link
          to="/inbox"
          className="mt-4 inline-block rounded-lg bg-blue-700 px-5 py-2.5 text-sm font-semibold text-white hover:bg-blue-800 dark:bg-blue-600 dark:hover:bg-blue-500"
        >
          Go to Inbox
        </Link>
      </div>
    );
  }

  const detail = detailQuery.data;
  const pending = pendingQuery.data;
  const isWaitingDecision =
    pending?.is_pending && pending.pending_type === "review";
  const isWaitingQuestion =
    pending?.is_pending && pending.pending_type === "investigator_question";
  const isApprovedStatus =
    detail?.status === "approved" || detail?.status === "auto_approved";

  return (
    <div className="space-y-4">
      {/* Header Bar */}
      <div className="flex flex-wrap items-center justify-between gap-3">
        <div className="flex flex-wrap items-center gap-3">
          <h1 className="text-xl font-bold text-slate-900 dark:text-white">
            {detail?.filename || "Review Invoice"}
          </h1>
          {detail && <StatusBadge status={detail.status} />}
          {detail && detail.decision_rounds > 0 && (
            <span className="text-xs tabular-nums text-slate-500 dark:text-slate-400">
              Modify round {detail.decision_rounds}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to={`/chat?recordId=${activeId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-blue-200 bg-blue-50 px-3 py-1.5 text-xs font-semibold text-blue-800 hover:bg-blue-100 dark:border-blue-800 dark:bg-blue-950/50 dark:text-blue-300"
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <span>Ask about this invoice</span>
          </Link>

          <div className="flex items-center gap-1 rounded-lg border border-slate-200 bg-white p-0.5 dark:border-[#1E3352] dark:bg-[#0B192E]">
            <button
              type="button"
              disabled={!prevId}
              onClick={() => prevId && navigate(`/review/${prevId}`)}
              title="Previous invoice (Shortcut: K)"
              className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 disabled:opacity-30 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <span className="px-2 text-xs font-medium tabular-nums text-slate-600 dark:text-slate-400">
              {currentIdx >= 0 ? `${currentIdx + 1} / ${queueItems.length}` : "—"}
            </span>
            <button
              type="button"
              disabled={!nextId}
              onClick={() => nextId && navigate(`/review/${nextId}`)}
              title="Next invoice (Shortcut: J)"
              className="rounded-md p-1.5 text-slate-600 hover:bg-slate-100 disabled:opacity-30 dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Investigator Question Pause Banner */}
      {isWaitingQuestion && (
        <form
          onSubmit={handleAnswerSubmit}
          className="rounded-xl border border-amber-300 bg-amber-50 p-4 shadow-sm dark:border-amber-800 dark:bg-amber-950/40"
        >
          <div className="flex items-start gap-3">
            <Bot className="mt-0.5 h-5 w-5 shrink-0 text-amber-700 dark:text-amber-400" />
            <div className="flex-1">
              <div className="text-sm font-semibold text-amber-900 dark:text-amber-200">
                Clarification needed before finishing verification
              </div>
              <p className="mt-1 text-sm text-amber-800 dark:text-amber-300">
                {pending.question}
              </p>
              <div className="mt-3 flex flex-wrap gap-2">
                <input
                  type="text"
                  required
                  value={answerText}
                  onChange={(e) => setAnswerText(e.target.value)}
                  placeholder="Type your answer..."
                  className="min-w-[240px] flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm text-slate-900 focus:outline-none dark:border-amber-700 dark:bg-[#0B192E] dark:text-white"
                />
                <button
                  type="submit"
                  disabled={submitting}
                  className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-4 py-2 text-sm font-semibold text-white hover:bg-amber-700 disabled:opacity-50"
                >
                  <Send className="h-4 w-4" />
                  <span>Send Answer</span>
                </button>
              </div>
            </div>
          </div>
        </form>
      )}

      {/* Tabs */}
      <div className="flex border-b border-slate-200 dark:border-[#1E3352]">
        {(
          [
            { key: "details", label: "Details & Form", Icon: CheckCircle2 },
            { key: "pipeline", label: "Pipeline Timeline", Icon: GitBranch },
            { key: "audit", label: "Decision & Audit History", Icon: History },
          ] as const
        ).map(({ key, label, Icon }) => (
          <button
            key={key}
            type="button"
            onClick={() => setActiveTab(key)}
            className={`inline-flex items-center gap-2 border-b-2 px-4 py-2.5 text-sm font-medium transition-colors ${
              activeTab === key
                ? "border-blue-700 text-blue-800 dark:border-blue-400 dark:text-blue-400"
                : "border-transparent text-slate-500 hover:text-slate-700 dark:text-slate-400 dark:hover:text-slate-200"
            }`}
          >
            <Icon className="h-4 w-4" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* Main Content */}
      {detailQuery.isLoading || !detail ? (
        <div className="h-96 animate-pulse rounded-xl bg-slate-200 dark:bg-slate-800" />
      ) : activeTab === "details" ? (
        <div className="grid gap-6 lg:grid-cols-12">
          {/* Left: Document Viewer */}
          <div className="lg:col-span-6">
            <DocumentViewer
              recordId={detail.id}
              filename={detail.filename}
              fileType={detail.file_type}
            />
          </div>

          {/* Right: Form, Flags, Investigator Notes, Decision Bar */}
          <div className="space-y-4 lg:col-span-6">
            {detail.flags.length > 0 && (
              <div className="rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300">
                  Safety Checks ({detail.flags.length} flag
                  {detail.flags.length === 1 ? "" : "s"})
                </h2>
                <ul className="mt-2.5 space-y-2">
                  {detail.flags.map((fl, i) => (
                    <li
                      key={`${fl.rule_id}-${i}`}
                      className={`flex items-start gap-2 rounded-lg p-2.5 text-xs ${
                        fl.severity === "hard"
                          ? "bg-rose-50 text-rose-800 dark:bg-rose-950/40 dark:text-rose-300"
                          : "bg-amber-50 text-amber-800 dark:bg-amber-950/40 dark:text-amber-300"
                      }`}
                    >
                      {fl.severity === "hard" ? (
                        <AlertOctagon className="mt-0.5 h-4 w-4 shrink-0" />
                      ) : (
                        <AlertTriangle className="mt-0.5 h-4 w-4 shrink-0" />
                      )}
                      <div>
                        <span className="font-semibold">
                          {fl.rule_id} ({fl.severity === "hard" ? "Must fix" : "Note"}):
                        </span>{" "}
                        {fl.message}
                      </div>
                    </li>
                  ))}
                </ul>
              </div>
            )}

            {(detail.investigation_summary || detail.agent_steps.length > 0) && (
              <div className="rounded-xl border border-blue-200 bg-blue-50/50 p-4 shadow-sm dark:border-blue-900 dark:bg-blue-950/20">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-blue-800 dark:text-blue-300">
                  <Bot className="h-4 w-4" />
                  <span>Verification Findings</span>
                </div>
                {detail.investigation_summary && (
                  <p className="mt-2 text-sm text-slate-800 dark:text-slate-200">
                    {detail.investigation_summary}
                  </p>
                )}
                {detail.agent_steps.length > 0 && (
                  <div className="mt-3 space-y-1.5">
                    {detail.agent_steps.map((step) => {
                      const formatted = formatToolStep(
                        step.tool_name,
                        step.result_summary
                      );
                      return (
                        <div
                          key={step.id}
                          className="rounded-lg bg-white px-3 py-2 text-xs text-slate-600 dark:bg-[#0B192E] dark:text-slate-300"
                        >
                          <span className="font-semibold text-slate-800 dark:text-white">
                            Step {step.step_number}: {formatted.title}
                          </span>{" "}
                          — {formatted.summary}
                        </div>
                      );
                    })}
                  </div>
                )}
              </div>
            )}

            <FieldEditor
              recordId={activeId}
              recordStatus={detail.status}
              values={formValues}
              initialValues={initialValues}
              onChange={(field, val) =>
                setFormValues((prev) => ({ ...prev, [field]: val }))
              }
              flags={detail.flags}
              reader1Values={detail.reader1_values}
              reader2Values={detail.reader2_values}
              reader2Quotes={detail.reader2_quotes}
              lineItems={detail.line_items}
              disabled={!isWaitingDecision}
            />

            {feedback && (
              <div
                role="status"
                className={`flex items-center justify-between gap-2 rounded-xl border px-4 py-3 text-sm font-medium ${
                  feedback.type === "success"
                    ? "border-emerald-200 bg-emerald-50 text-emerald-800 dark:border-emerald-900 dark:bg-emerald-950/40 dark:text-emerald-300"
                    : "border-rose-200 bg-rose-50 text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300"
                }`}
              >
                <div className="flex items-center gap-2">
                  {feedback.type === "success" ? (
                    <CheckCircle2 className="h-4 w-4 shrink-0" />
                  ) : (
                    <AlertCircle className="h-4 w-4 shrink-0" />
                  )}
                  <span>{feedback.text}</span>
                </div>
                <button
                  type="button"
                  onClick={() => setFeedback(null)}
                  aria-label="Dismiss message"
                  className="rounded p-0.5 opacity-70 hover:opacity-100"
                >
                  <X className="h-4 w-4" />
                </button>
              </div>
            )}

            {isDetailProcessing || pendingQuery.isLoading ? (
              <div className="flex items-center gap-2 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-500 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-400">
                <Loader2 className="h-3.5 w-3.5 animate-spin" />
                <span>Checking review status...</span>
              </div>
            ) : isWaitingDecision ? (
              <DecisionBar
                flags={detail.flags}
                userRole={user.role}
                hasEdits={hasEdits}
                isSubmitting={submitting}
                onApprove={(reason) => handleDecision("approve", reason)}
                onModify={(instruction, reason, instructionMode) =>
                  handleDecision("modify", reason, instruction, instructionMode)
                }
                onReject={(reason) => handleDecision("reject", reason)}
                onExportNavigate={() => navigate("/downloads")}
              />
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-slate-50 p-4 text-xs text-slate-600 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-400">
                <span>
                  This invoice is{" "}
                  <strong className="uppercase">
                    {detail.status.replace(/_/g, " ")}
                  </strong>{" "}
                  and is not paused for a review decision.
                </span>
                {user.role !== "uploader" && (
                  <div className="flex flex-wrap items-center gap-2">
                    <button
                      type="button"
                      disabled={exportingPdf}
                      onClick={handleDownloadPdf}
                      className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-700 hover:bg-slate-100 disabled:opacity-50 dark:border-[#1E3352] dark:bg-[#10223D] dark:text-slate-200 dark:hover:bg-[#162D4F]"
                    >
                      {exportingPdf ? (
                        <Loader2 className="h-3.5 w-3.5 animate-spin" />
                      ) : (
                        <FileText className="h-3.5 w-3.5" />
                      )}
                      <span>Evidence PDF</span>
                    </button>

                    {isApprovedStatus && user.role === "admin" && (
                      <>
                        <button
                          type="button"
                          disabled={pushingXero}
                          onClick={handlePushXero}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-blue-600 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-700 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
                        >
                          {pushingXero ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to Xero</span>
                        </button>

                        <button
                          type="button"
                          disabled={pushingQB}
                          onClick={handlePushQuickBooks}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-700 px-3 py-2 text-xs font-semibold text-white hover:bg-emerald-800 disabled:opacity-50 dark:bg-emerald-600 dark:hover:bg-emerald-500"
                        >
                          {pushingQB ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to QuickBooks</span>
                        </button>

                        <button
                          type="button"
                          disabled={pushingDestination !== null}
                          onClick={() => handlePushDestination("notion")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-slate-800 px-3 py-2 text-xs font-semibold text-white hover:bg-slate-900 disabled:opacity-50 dark:bg-slate-700 dark:hover:bg-slate-600"
                        >
                          {pushingDestination === "notion" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to Notion</span>
                        </button>

                        <button
                          type="button"
                          disabled={pushingDestination !== null}
                          onClick={() => handlePushDestination("airtable")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-amber-600 px-3 py-2 text-xs font-semibold text-white hover:bg-amber-700 disabled:opacity-50 dark:bg-amber-600 dark:hover:bg-amber-500"
                        >
                          {pushingDestination === "airtable" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to Airtable</span>
                        </button>

                        <button
                          type="button"
                          disabled={pushingDestination !== null}
                          onClick={() => handlePushDestination("zoho_books")}
                          className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50 dark:bg-indigo-600 dark:hover:bg-indigo-500"
                        >
                          {pushingDestination === "zoho_books" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to Zoho Books</span>
                        </button>

                        <button
                          type="button"
                          disabled={pushingDestination !== null}
                          onClick={() => handlePushDestination("freshbooks")}
                          title="Configured as bill: creates an unpaid FreshBooks bill. Configured as expense: creates a FreshBooks expense."
                          className="inline-flex items-center gap-1.5 rounded-lg bg-teal-600 px-3 py-2 text-xs font-semibold text-white hover:bg-teal-700 disabled:opacity-50 dark:bg-teal-600 dark:hover:bg-teal-500"
                        >
                          {pushingDestination === "freshbooks" ? (
                            <Loader2 className="h-3.5 w-3.5 animate-spin" />
                          ) : (
                            <UploadCloud className="h-3.5 w-3.5" />
                          )}
                          <span>Push to FreshBooks</span>
                        </button>
                      </>
                    )}
                  </div>
                )}
              </div>
            )}
          </div>
        </div>
      ) : activeTab === "pipeline" ? (
        <div className="rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
              Recorded Steps for This Document
            </h2>
            <Link
              to={`/pipeline/${detail.id}`}
              className="text-xs font-semibold text-blue-700 hover:underline dark:text-blue-400"
            >
              Open Full Interactive Flow Chart →
            </Link>
          </div>
          {eventsQuery.isLoading ? (
            <div className="h-32 animate-pulse rounded-lg bg-slate-100 dark:bg-slate-800" />
          ) : (eventsQuery.data || []).length === 0 ? (
            <p className="text-sm text-slate-500">No step events logged yet.</p>
          ) : (
            <div className="space-y-2">
              {(eventsQuery.data || []).map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-slate-200 px-4 py-2.5 text-sm dark:border-[#1E3352]"
                >
                  <div className="flex items-center gap-3">
                    <span className="font-semibold capitalize text-slate-900 dark:text-white">
                      {ev.step.replace(/_/g, " ")}
                    </span>
                    <StatusBadge status={ev.status} />
                  </div>
                  <div className="text-xs tabular-nums text-slate-500">
                    {ev.model_id ? `Engine: ${ev.model_id} • ` : ""}
                    {ev.duration_ms !== null && ev.duration_ms !== undefined
                      ? `${ev.duration_ms} ms`
                      : "—"}
                  </div>
                </div>
              ))}
            </div>
          )}
        </div>
      ) : (
        <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-5 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
          <h2 className="text-sm font-semibold text-slate-900 dark:text-white">
            Decisions &amp; Audit History
          </h2>
          {detail.decisions.length === 0 && detail.audit_events.length === 0 ? (
            <p className="text-sm text-slate-500">No history recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {detail.audit_events.map((a) => (
                <div
                  key={a.id}
                  className="rounded-lg border border-slate-200 p-3 text-xs dark:border-[#1E3352]"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-slate-900 dark:text-white">
                      {formatEventLabel(a.event_type)}
                    </span>
                    <span className="text-slate-500">
                      {a.actor} • {new Date(a.created_at).toLocaleString()}
                    </span>
                  </div>
                  <p className="mt-1 text-xs text-slate-600 dark:text-slate-300">
                    {formatAuditSummary(a.event_type, a.payload)}
                  </p>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}