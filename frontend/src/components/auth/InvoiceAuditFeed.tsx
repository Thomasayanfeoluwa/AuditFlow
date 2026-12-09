import { useEffect, useState } from "react";
import { AnimatePresence, motion, useReducedMotion } from "framer-motion";
import {
  AlertTriangle,
  CheckCircle2,
  Clock,
  FileCheck2,
  RefreshCw,
  ShieldAlert,
} from "lucide-react";

type AuditEventKind = "verified" | "flagged" | "reconciled";

interface AuditEvent {
  id: string;
  invoiceId: string;
  vendor: string;
  amount: string;
  stageLabel: string;
  statusLabel: string;
  detail: string;
  meta: string;
  kind: AuditEventKind;
}

const AUDIT_EVENTS: AuditEvent[] = [
  {
    id: "evt-1",
    invoiceId: "INV-2026-4092",
    vendor: "CloudScale Infrastructure Ltd",
    amount: "$14,820.00",
    stageLabel: "Invoice Math & Tax Check",
    statusLabel: "Math & Tax Verified",
    detail: "Dual-reader extraction matched 12 line items, subtotal, and 7.5% VAT.",
    meta: "Confidence 99.4% • 1.8s",
    kind: "verified",
  },
  {
    id: "evt-2",
    invoiceId: "INV-2026-4095",
    vendor: "Northstar Freight & Logistics",
    amount: "$6,340.50",
    stageLabel: "Duplicate & Anomaly Guard",
    statusLabel: "Duplicate Bill Flagged",
    detail: "Matched prior bill #4095 in Xero/QuickBooks ledger within 14-day window.",
    meta: "Risk Score 94/100 • Held for Review",
    kind: "flagged",
  },
  {
    id: "evt-3",
    invoiceId: "INV-2026-4101",
    vendor: "Apex Legal Advisory LLP",
    amount: "$9,150.00",
    stageLabel: "Ledger Sync & Reconciliation",
    statusLabel: "Ledger Reconciled",
    detail: "Draft bill synced to QuickBooks & Google Sheets; Slack alert dispatched.",
    meta: "Synced 09:42 UTC • Audit Trail #882",
    kind: "reconciled",
  },
];

// Institutional damped easing — crisp transitions without bounce
const EASE_OUT_EXPO: [number, number, number, number] = [0.22, 1, 0.36, 1];

export function InvoiceAuditFeed() {
  const prefersReducedMotion = useReducedMotion();
  const [activeIndex, setActiveIndex] = useState(0);

  useEffect(() => {
    if (prefersReducedMotion) return;
    const timer = setInterval(() => {
      setActiveIndex((prev) => (prev + 1) % AUDIT_EVENTS.length);
    }, 4500);
    return () => clearInterval(timer);
  }, [prefersReducedMotion]);

  const active = AUDIT_EVENTS[activeIndex];

  return (
    <div className="w-full space-y-3">
      {/* Stream Header */}
      <div className="flex items-center justify-between text-xs text-slate-400">
        <div className="flex items-center gap-2 font-medium text-slate-300">
          <span className="h-2 w-2 rounded-full bg-[#14B8A6]" aria-hidden="true" />
          <span>Live Verification Pipeline</span>
        </div>
        <div className="flex items-center gap-1.5">
          {AUDIT_EVENTS.map((evt, idx) => (
            <button
              key={evt.id}
              type="button"
              onClick={() => setActiveIndex(idx)}
              aria-label={`View ${evt.invoiceId}`}
              className={`h-1.5 rounded-full transition-all duration-200 ${
                idx === activeIndex
                  ? "w-5 bg-[#14B8A6]"
                  : "w-1.5 bg-slate-600 hover:bg-slate-500"
              }`}
            />
          ))}
        </div>
      </div>

      {/* Glassmorphic Audit Card */}
      <div className="relative overflow-hidden rounded-xl border border-white/10 bg-white/[0.04] p-5 backdrop-blur-md">
        <AnimatePresence mode="wait">
          <motion.div
            key={active.id}
            initial={prefersReducedMotion ? false : { opacity: 0, y: 6 }}
            animate={{ opacity: 1, y: 0 }}
            exit={prefersReducedMotion ? undefined : { opacity: 0, y: -6 }}
            transition={{ duration: 0.28, ease: EASE_OUT_EXPO }}
            className="space-y-3.5"
          >
            <div className="flex items-start justify-between gap-3">
              <div>
                <div className="text-[11px] font-semibold uppercase tracking-wider text-slate-400">
                  {active.stageLabel}
                </div>
                <div className="mt-1 flex items-center gap-2.5">
                  <span className="font-mono text-sm font-bold tabular-nums text-white">
                    {active.invoiceId}
                  </span>
                  <span className="text-slate-500">•</span>
                  <span className="text-sm font-semibold tabular-nums text-slate-100">
                    {active.amount}
                  </span>
                </div>
                <div className="mt-0.5 text-xs text-slate-300">{active.vendor}</div>
              </div>

              {/* Strictly separated audit status badges (never color alone) */}
              {active.kind === "verified" && (
                <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-emerald-500/30 bg-[#15803D]/20 px-2.5 py-1 text-[11px] font-semibold text-emerald-300">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>{active.statusLabel}</span>
                </span>
              )}

              {active.kind === "flagged" && (
                <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-amber-500/30 bg-[#B45309]/20 px-2.5 py-1 text-[11px] font-semibold text-amber-300">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  <span>{active.statusLabel}</span>
                </span>
              )}

              {active.kind === "reconciled" && (
                <span className="inline-flex shrink-0 items-center gap-1.5 rounded-md border border-blue-500/30 bg-[#2563EB]/20 px-2.5 py-1 text-[11px] font-semibold text-blue-200">
                  <RefreshCw className="h-3.5 w-3.5" />
                  <span>{active.statusLabel}</span>
                </span>
              )}
            </div>

            <p className="text-xs leading-relaxed text-slate-300">{active.detail}</p>

            {active.kind === "reconciled" && (
              <div className="h-1.5 w-full overflow-hidden rounded-full bg-slate-800/80">
                <motion.div
                  initial={prefersReducedMotion ? { width: "100%" } : { width: "20%" }}
                  animate={{ width: "100%" }}
                  transition={{ duration: 1.2, ease: EASE_OUT_EXPO }}
                  className="h-full rounded-full bg-[#14B8A6]"
                />
              </div>
            )}

            <div className="flex items-center justify-between border-t border-white/10 pt-3 text-[11px] text-slate-400">
              <span className="flex items-center gap-1.5 tabular-nums">
                {active.kind === "flagged" ? (
                  <ShieldAlert className="h-3.5 w-3.5 text-amber-400" />
                ) : active.kind === "reconciled" ? (
                  <Clock className="h-3.5 w-3.5 text-blue-400" />
                ) : (
                  <FileCheck2 className="h-3.5 w-3.5 text-emerald-400" />
                )}
                <span>{active.meta}</span>
              </span>
              <span className="font-mono text-[10px] uppercase tracking-wider text-slate-400">
                Dual-Reader AI
              </span>
            </div>
          </motion.div>
        </AnimatePresence>
      </div>

      {/* Compact Selector Strip */}
      <div className="grid grid-cols-3 gap-2">
        {AUDIT_EVENTS.map((evt, idx) => {
          const isCurrent = idx === activeIndex;
          return (
            <button
              key={evt.id}
              type="button"
              onClick={() => setActiveIndex(idx)}
              className={`rounded-lg border px-3 py-2 text-left transition-colors duration-150 ${
                isCurrent
                  ? "border-[#14B8A6]/45 bg-[#0F766E]/20 text-white"
                  : "border-white/10 bg-white/[0.02] text-slate-400 hover:bg-white/[0.05] hover:text-slate-200"
              }`}
            >
              <div className="font-mono text-[10px] font-semibold tabular-nums">
                {evt.invoiceId}
              </div>
              <div className="mt-0.5 truncate text-[11px] font-medium">
                {evt.kind === "verified"
                  ? "Math Verified"
                  : evt.kind === "flagged"
                    ? "Duplicate Flag"
                    : "Reconciled"}
              </div>
            </button>
          );
        })}
      </div>
    </div>
  );
}
