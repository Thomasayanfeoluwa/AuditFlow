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
  GitBranch,
  History,
  Loader2,
  MessageSquare,
  Send,
  UploadCloud,
} from "lucide-react";
import {
  fetchRecordDetail,
  fetchRecordEvents,
  fetchRecordPending,
  fetchRecords,
  pushRecordToXero,
  submitDecision,
  submitInvestigatorAnswer,
  User,
} from "../api/client";
import { DecisionBar } from "../components/DecisionBar";
import { DocumentViewer } from "../components/DocumentViewer";
import { FieldEditor, InvoiceFormValues } from "../components/FieldEditor";
import { StatusBadge } from "../components/StatusBadge";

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
  const [feedback, setFeedback] = useState<{
    type: "success" | "error";
    text: string;
  } | null>(null);

  // Load review queue for next/prev navigation and default selection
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
  });

  const pendingQuery = useQuery({
    queryKey: ["record-pending", activeId],
    queryFn: () => fetchRecordPending(activeId!),
    enabled: Boolean(activeId),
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
      setFeedback(null);
    }
  }, [detailQuery.data]);

  // Keyboard shortcuts: J (next), K (previous)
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
    instruction?: string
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
        text: "Answer submitted. The investigator completed its check.",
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

  if (queueQuery.isLoading) {
    return (
      <div className="space-y-4">
        <div className="h-10 w-64 animate-pulse rounded-lg bg-zinc-200 dark:bg-zinc-800" />
        <div className="grid gap-6 lg:grid-cols-2">
          <div className="h-[520px] animate-pulse rounded-xl bg-zinc-200 dark:bg-zinc-800" />
          <div className="h-[520px] animate-pulse rounded-xl bg-zinc-200 dark:bg-zinc-800" />
        </div>
      </div>
    );
  }

  if (!activeId) {
    return (
      <div className="rounded-2xl border border-zinc-200 bg-white p-12 text-center shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
        <CheckCircle2 className="mx-auto h-12 w-12 text-emerald-500" />
        <h2 className="mt-3 text-lg font-semibold text-zinc-900 dark:text-white">
          No invoices waiting in the review queue
        </h2>
        <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
          Upload a document in the Inbox to start reviewing.
        </p>
        <Link
          to="/inbox"
          className="mt-4 inline-block rounded-lg bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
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
          <h1 className="text-xl font-bold text-zinc-900 dark:text-white">
            {detail?.filename || "Review Invoice"}
          </h1>
          {detail && <StatusBadge status={detail.status} />}
          {detail && (
            <span className="text-xs text-zinc-500 dark:text-zinc-400">
              Version {detail.version}
              {detail.decision_rounds > 0
                ? ` • Modify round ${detail.decision_rounds}`
                : ""}
            </span>
          )}
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to={`/chat?recordId=${activeId}`}
            className="inline-flex items-center gap-1.5 rounded-lg border border-indigo-200 bg-indigo-50 px-3 py-1.5 text-xs font-semibold text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <span>Ask about this document</span>
          </Link>

          <div className="flex items-center gap-1 rounded-lg border border-zinc-200 bg-white p-0.5 dark:border-zinc-800 dark:bg-[#111113]">
            <button
              type="button"
              disabled={!prevId}
              onClick={() => prevId && navigate(`/review/${prevId}`)}
              title="Previous invoice (Shortcut: K)"
              className="rounded-md p-1.5 text-zinc-600 hover:bg-zinc-100 disabled:opacity-30 dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
              <ChevronLeft className="h-4 w-4" />
            </button>
            <span className="px-2 text-xs font-medium text-zinc-600 dark:text-zinc-400">
              {currentIdx >= 0 ? `${currentIdx + 1} / ${queueItems.length}` : "—"}
            </span>
            <button
              type="button"
              disabled={!nextId}
              onClick={() => nextId && navigate(`/review/${nextId}`)}
              title="Next invoice (Shortcut: J)"
              className="rounded-md p-1.5 text-zinc-600 hover:bg-zinc-100 disabled:opacity-30 dark:text-zinc-300 dark:hover:bg-zinc-800"
            >
              <ChevronRight className="h-4 w-4" />
            </button>
          </div>
        </div>
      </div>

      {/* Feedback Notification */}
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
                The Investigator has a question before finishing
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
                  className="min-w-[240px] flex-1 rounded-lg border border-amber-300 bg-white px-3 py-2 text-sm text-zinc-900 focus:outline-none dark:border-amber-700 dark:bg-[#111113] dark:text-white"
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
      <div className="flex border-b border-zinc-200 dark:border-zinc-800">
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
                ? "border-indigo-600 text-indigo-600 dark:border-indigo-400 dark:text-indigo-400"
                : "border-transparent text-zinc-500 hover:text-zinc-700 dark:text-zinc-400 dark:hover:text-zinc-200"
            }`}
          >
            <Icon className="h-4 w-4" />
            <span>{label}</span>
          </button>
        ))}
      </div>

      {/* Main Content */}
      {detailQuery.isLoading || !detail ? (
        <div className="h-96 animate-pulse rounded-xl bg-zinc-200 dark:bg-zinc-800" />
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
            {/* General / Unmapped Flags Summary */}
            {detail.flags.length > 0 && (
              <div className="rounded-xl border border-zinc-200 bg-white p-4 shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
                <h2 className="text-xs font-semibold uppercase tracking-wide text-zinc-700 dark:text-zinc-300">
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

            {/* Investigator Notes & Steps */}
            {(detail.investigation_summary || detail.agent_steps.length > 0) && (
              <div className="rounded-xl border border-indigo-200 bg-indigo-50/40 p-4 shadow-sm dark:border-indigo-900 dark:bg-indigo-950/20">
                <div className="flex items-center gap-2 text-xs font-semibold uppercase tracking-wide text-indigo-800 dark:text-indigo-300">
                  <Bot className="h-4 w-4" />
                  <span>Investigator Findings</span>
                </div>
                {detail.investigation_summary && (
                  <p className="mt-2 text-sm text-zinc-800 dark:text-zinc-200">
                    {detail.investigation_summary}
                  </p>
                )}
                {detail.agent_steps.length > 0 && (
                  <div className="mt-3 space-y-1.5">
                    {detail.agent_steps.map((step) => (
                      <div
                        key={step.id}
                        className="rounded-lg bg-white px-3 py-2 text-xs text-zinc-600 dark:bg-[#111113] dark:text-zinc-300"
                      >
                        <span className="font-semibold text-zinc-800 dark:text-white">
                          Step {step.step_number}: {step.tool_name}
                        </span>{" "}
                        {step.result_summary ? `— ${step.result_summary}` : ""}
                      </div>
                    ))}
                  </div>
                )}
              </div>
            )}

            <FieldEditor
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

            {isWaitingDecision ? (
              <DecisionBar
                flags={detail.flags}
                userRole={user.role}
                hasEdits={hasEdits}
                isSubmitting={submitting}
                onApprove={(reason) => handleDecision("approve", reason)}
                onModify={(instruction, reason) =>
                  handleDecision("modify", reason, instruction)
                }
                onReject={(reason) => handleDecision("reject", reason)}
                onExportNavigate={() => navigate("/downloads")}
              />
            ) : (
              <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-zinc-200 bg-zinc-50 p-4 text-xs text-zinc-600 dark:border-zinc-800 dark:bg-[#111113] dark:text-zinc-400">
                <span>
                  This record is currently{" "}
                  <strong className="uppercase">
                    {detail.status.replace(/_/g, " ")}
                  </strong>{" "}
                  and is not paused for a review decision.
                </span>
                {isApprovedStatus && user.role === "admin" && (
                  <button
                    type="button"
                    disabled={pushingXero}
                    onClick={handlePushXero}
                    className="inline-flex items-center gap-1.5 rounded-lg bg-indigo-600 px-3.5 py-2 text-xs font-semibold text-white hover:bg-indigo-700 disabled:opacity-50"
                  >
                    {pushingXero ? (
                      <Loader2 className="h-3.5 w-3.5 animate-spin" />
                    ) : (
                      <UploadCloud className="h-3.5 w-3.5" />
                    )}
                    <span>Push to Xero (Draft Bill)</span>
                  </button>
                )}
              </div>
            )}
          </div>
        </div>
      ) : activeTab === "pipeline" ? (
        <div className="rounded-xl border border-zinc-200 bg-white p-5 shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
          <div className="mb-4 flex items-center justify-between">
            <h2 className="text-sm font-semibold text-zinc-900 dark:text-white">
              Recorded Steps for This Document
            </h2>
            <Link
              to={`/pipeline/${detail.id}`}
              className="text-xs font-semibold text-indigo-600 hover:underline dark:text-indigo-400"
            >
              Open Full Interactive Flow Chart →
            </Link>
          </div>
          {eventsQuery.isLoading ? (
            <div className="h-32 animate-pulse rounded-lg bg-zinc-100 dark:bg-zinc-800" />
          ) : (eventsQuery.data || []).length === 0 ? (
            <p className="text-sm text-zinc-500">No step events logged yet.</p>
          ) : (
            <div className="space-y-2">
              {(eventsQuery.data || []).map((ev) => (
                <div
                  key={ev.id}
                  className="flex flex-wrap items-center justify-between gap-2 rounded-lg border border-zinc-200 px-4 py-2.5 text-sm dark:border-zinc-800"
                >
                  <div className="flex items-center gap-3">
                    <span className="font-semibold capitalize text-zinc-900 dark:text-white">
                      {ev.step.replace(/_/g, " ")}
                    </span>
                    <StatusBadge status={ev.status} />
                  </div>
                  <div className="text-xs text-zinc-500">
                    {ev.model_id ? `Model: ${ev.model_id} • ` : ""}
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
        <div className="space-y-4 rounded-xl border border-zinc-200 bg-white p-5 shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
          <h2 className="text-sm font-semibold text-zinc-900 dark:text-white">
            Decisions &amp; Audit History
          </h2>
          {detail.decisions.length === 0 && detail.audit_events.length === 0 ? (
            <p className="text-sm text-zinc-500">No history recorded yet.</p>
          ) : (
            <div className="space-y-2">
              {detail.audit_events.map((a) => (
                <div
                  key={a.id}
                  className="rounded-lg border border-zinc-200 p-3 text-xs dark:border-zinc-800"
                >
                  <div className="flex flex-wrap items-center justify-between gap-2">
                    <span className="font-semibold text-zinc-900 dark:text-white">
                      {a.event_type}
                    </span>
                    <span className="text-zinc-500">
                      {a.actor} • {new Date(a.created_at).toLocaleString()}
                    </span>
                  </div>
                  <pre className="mt-1.5 overflow-x-auto text-[11px] text-zinc-600 dark:text-zinc-400">
                    {JSON.stringify(a.payload, null, 2)}
                  </pre>
                </div>
              ))}
            </div>
          )}
        </div>
      )}
    </div>
  );
}