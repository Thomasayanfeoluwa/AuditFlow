import { useEffect, useState } from "react";
import {
  AlertOctagon,
  Ban,
  CheckCircle2,
  Download,
  Loader2,
  RefreshCw,
} from "lucide-react";
import { FlagItem, Role } from "../api/client";

const REJECT_REASONS = [
  { value: "wrong_company", label: "Wrong company" },
  { value: "suspected_fake", label: "Suspected fake invoice" },
  { value: "duplicate", label: "Duplicate invoice" },
  { value: "wrong_amount", label: "Wrong amount" },
  { value: "other", label: "Other reason" },
];

interface DecisionBarProps {
  flags: FlagItem[];
  userRole: Role;
  hasEdits: boolean;
  isSubmitting: boolean;
  onApprove: (reason: string) => void;
  onModify: (
    instruction: string,
    reason: string,
    instructionMode?: "note" | "research"
  ) => void;
  onReject: (reason: string) => void;
  onExportNavigate?: (format: string) => void;
  disabled?: boolean;
}

export function DecisionBar({
  flags,
  userRole,
  hasEdits,
  isSubmitting,
  onApprove,
  onModify,
  onReject,
  onExportNavigate,
  disabled = false,
}: DecisionBarProps) {
  const [instruction, setInstruction] = useState("");
  const [askInvestigator, setAskInvestigator] = useState(false);
  const [reason, setReason] = useState("");
  const [showRejectBox, setShowRejectBox] = useState(false);
  const [rejectReason, setRejectReason] = useState("wrong_amount");
  const [showExportMenu, setShowExportMenu] = useState(false);

  const isReasonOverridableDateHard = (f: FlagItem) =>
    f.severity === "hard" &&
    (f.rule_id === "R11" || f.rule_id === "R14") &&
    f.field === "invoice_date";

  const hasR7 = flags.some((f) => f.rule_id === "R7");
  const hasOverridableDateHard = flags.some(isReasonOverridableDateHard);
  const hasOtherHard = flags.some(
    (f) =>
      f.severity === "hard" &&
      f.rule_id !== "R7" &&
      !isReasonOverridableDateHard(f)
  );
  const hasSoft = flags.some((f) => f.severity === "soft");

  const r7BlockedForUser = hasR7 && userRole !== "admin";
  const dateHardBlockedForUser =
    hasOverridableDateHard &&
    userRole !== "reviewer" &&
    userRole !== "admin";
  const hardBlocked =
    (hasOtherHard && !hasEdits) ||
    r7BlockedForUser ||
    dateHardBlockedForUser;
  const reasonRequiredForApprove =
    hasSoft ||
    (hasR7 && userRole === "admin") ||
    hasOverridableDateHard;
  const missingReason = reasonRequiredForApprove && !reason.trim();
  const canApprove = !disabled && !isSubmitting && !hardBlocked && !missingReason;

  const triggerModify = () => {
    const text = instruction.trim();
    if (!hasEdits && !text) return;
    const mode: "note" | "research" =
      askInvestigator && text ? "research" : "note";
    onModify(text, reason.trim(), mode);
    setInstruction("");
    setAskInvestigator(false);
  };

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.tagName === "SELECT" ||
        target?.isContentEditable;
      if (isInput || disabled || isSubmitting) return;

      const key = e.key.toLowerCase();
      if (key === "a" && canApprove) {
        e.preventDefault();
        onApprove(reason.trim());
      } else if (key === "r") {
        e.preventDefault();
        setShowRejectBox(true);
      } else if (key === "m" && (hasEdits || instruction.trim())) {
        e.preventDefault();
        const text = instruction.trim();
        const mode: "note" | "research" =
          askInvestigator && text ? "research" : "note";
        onModify(text, reason.trim(), mode);
        setInstruction("");
        setAskInvestigator(false);
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, [
    askInvestigator,
    canApprove,
    disabled,
    hasEdits,
    instruction,
    isSubmitting,
    onApprove,
    onModify,
    reason,
  ]);

  return (
    <div className="space-y-4 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
      {/* Instruction box for Modify */}
      <div>
        <label
          htmlFor="modify-instruction"
          className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
        >
          Re-check Instruction (Submitted via Modify)
        </label>
        <textarea
          id="modify-instruction"
          rows={2}
          disabled={disabled || isSubmitting}
          value={instruction}
          onChange={(e) => setInstruction(e.target.value)}
          placeholder="Optional note or re-check instruction, then click Modify (M)..."
          className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-blue-500"
        />
        <label className="mt-2 flex items-center gap-2 text-xs text-slate-600 dark:text-slate-300">
          <input
            id="ask-investigator-toggle"
            type="checkbox"
            disabled={disabled || isSubmitting || !instruction.trim()}
            checked={askInvestigator && Boolean(instruction.trim())}
            onChange={(e) => setAskInvestigator(e.target.checked)}
            className="h-3.5 w-3.5 rounded border-slate-300 text-blue-700 focus:ring-blue-600 disabled:opacity-40"
          />
          <span>
            Ask AI Investigator to re-check (runs AI verification, ~15–25s; leave unchecked for instant save)
          </span>
        </label>
      </div>

      {/* Written reason (required for soft notes or Admin R7 override) */}
      <div>
        <label
          htmlFor="decision-reason"
          className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
        >
          Reason / Reviewer Note{" "}
          {reasonRequiredForApprove && (
            <span className="text-rose-600 dark:text-rose-400">
              (Required before approving)
            </span>
          )}
        </label>
        <input
          id="decision-reason"
          type="text"
          disabled={disabled || isSubmitting}
          value={reason}
          onChange={(e) => setReason(e.target.value)}
          placeholder={
            hasR7
              ? "Admin override reason for duplicate invoice..."
              : hasOverridableDateHard
                ? "Confirm the invoice date from the document (e.g. 'Confirmed dd/mm/yyyy date')..."
                : hasSoft
                  ? "Explain why you are approving this note..."
                  : "Optional note for the audit log..."
          }
          className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-blue-500"
        />
      </div>

      {/* Guardrail alerts */}
      {r7BlockedForUser && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
          <AlertOctagon className="h-4 w-4 shrink-0" />
          <span>
            Duplicate invoice (R7): Only an Admin can override a duplicate block.
          </span>
        </div>
      )}

      {!r7BlockedForUser && hasOtherHard && !hasEdits && (
        <div className="flex items-center gap-2 rounded-lg border border-rose-200 bg-rose-50 px-3 py-2 text-xs font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/50 dark:text-rose-300">
          <AlertOctagon className="h-4 w-4 shrink-0" />
          <span>
            Hard errors must be fixed before approving. Edit the red-highlighted
            fields above, or submit a Modify instruction.
          </span>
        </div>
      )}

      {!r7BlockedForUser && !hasOtherHard && hasOverridableDateHard && !hasEdits && (
        <div className="flex items-center gap-2 rounded-lg border border-amber-200 bg-amber-50 px-3 py-2 text-xs font-medium text-amber-800 dark:border-amber-900 dark:bg-amber-950/40 dark:text-amber-300">
          <AlertOctagon className="h-4 w-4 shrink-0" />
          <span>
            Date check (R11/R14 on invoice date): verify the date on the document
            and enter a written reason below to approve, or edit the field above.
          </span>
        </div>
      )}

      {/* Reject Confirmation Panel */}
      {showRejectBox && (
        <div className="rounded-lg border border-rose-200 bg-rose-50/70 p-3 dark:border-rose-900 dark:bg-rose-950/30">
          <label
            htmlFor="reject-reason-select"
            className="block text-xs font-semibold text-rose-900 dark:text-rose-200"
          >
            Select reason for rejection
          </label>
          <div className="mt-2 flex flex-wrap items-center gap-2">
            <select
              id="reject-reason-select"
              value={rejectReason}
              onChange={(e) => setRejectReason(e.target.value)}
              className="rounded-lg border border-rose-300 bg-white px-3 py-2 text-sm text-slate-900 focus:outline-none dark:border-rose-800 dark:bg-[#0B192E] dark:text-white"
            >
              {REJECT_REASONS.map((opt) => (
                <option key={opt.value} value={opt.value}>
                  {opt.label}
                </option>
              ))}
            </select>
            <button
              type="button"
              disabled={isSubmitting}
              onClick={() => {
                setShowRejectBox(false);
                onReject(rejectReason);
              }}
              className="rounded-lg bg-rose-600 px-4 py-2 text-sm font-semibold text-white hover:bg-rose-700 disabled:opacity-50"
            >
              Confirm Reject
            </button>
            <button
              type="button"
              onClick={() => setShowRejectBox(false)}
              className="rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-slate-800 dark:text-slate-300"
            >
              Cancel
            </button>
          </div>
        </div>
      )}

      {/* Action Buttons */}
      <div className="flex flex-wrap items-center justify-between gap-3 pt-1">
        <div className="flex flex-wrap items-center gap-2.5">
          <button
            type="button"
            disabled={!canApprove}
            onClick={() => onApprove(reason.trim())}
            title="Approve (Shortcut: A)"
            className="inline-flex items-center gap-2 rounded-lg bg-emerald-600 px-5 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
          >
            {isSubmitting ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <CheckCircle2 className="h-4 w-4" />
            )}
            <span>Approve (A)</span>
          </button>

          <button
            type="button"
            disabled={
              disabled || isSubmitting || (!hasEdits && !instruction.trim())
            }
            onClick={triggerModify}
            title="Modify and re-check (Shortcut: M)"
            className="inline-flex items-center gap-2 rounded-lg bg-blue-700 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
          >
            <RefreshCw className={`h-4 w-4 ${isSubmitting ? "animate-spin" : ""}`} />
            <span>{isSubmitting ? "Checking..." : "Modify (M)"}</span>
          </button>

          <button
            type="button"
            disabled={disabled || isSubmitting}
            onClick={() => setShowRejectBox((v) => !v)}
            title="Reject (Shortcut: R)"
            className="inline-flex items-center gap-2 rounded-lg border border-rose-300 bg-white px-4 py-2.5 text-sm font-semibold text-rose-700 hover:bg-rose-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-rose-800 dark:bg-[#0B192E] dark:text-rose-400 dark:hover:bg-rose-950/40"
          >
            <Ban className="h-4 w-4" />
            <span>Reject (R)</span>
          </button>
        </div>

        {/* Approve & Export quick menu */}
        {onExportNavigate && (
          <div className="relative">
            <button
              type="button"
              onClick={() => setShowExportMenu((v) => !v)}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-slate-800 dark:text-slate-200 dark:hover:bg-slate-700"
            >
              <Download className="h-3.5 w-3.5" />
              <span>Export options</span>
            </button>
            {showExportMenu && (
              <div className="absolute bottom-full right-0 z-20 mb-1 w-40 rounded-lg border border-slate-200 bg-white py-1 shadow-lg dark:border-[#1E3352] dark:bg-slate-800">
                {["PDF", "Excel", "CSV", "JSON"].map((fmt) => (
                  <button
                    key={fmt}
                    type="button"
                    onClick={() => {
                      setShowExportMenu(false);
                      onExportNavigate(fmt.toLowerCase());
                    }}
                    className="block w-full px-3 py-1.5 text-left text-xs text-slate-700 hover:bg-slate-100 dark:text-slate-200 dark:hover:bg-slate-700"
                  >
                    Export as {fmt}
                  </button>
                ))}
              </div>
            )}
          </div>
        )}
      </div>
    </div>
  );
}