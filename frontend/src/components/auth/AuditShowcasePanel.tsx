import { motion, useReducedMotion } from "framer-motion";
import { CheckCircle2, Lock, ShieldCheck } from "lucide-react";
import { InvoiceAuditFeed } from "./InvoiceAuditFeed";

const CAPABILITY_PILLS = [
  "Dual-Reader AI Extraction",
  "3-Way Math & Tax Guard",
  "Xero & QuickBooks Sync",
  "Connected Apps & Audit Trail",
];

/**
 * Right-hand institutional showcase panel.
 * Uses deep navy (#0B1F3A) with slow (24-34s) transform/opacity ambient layers
 * to remain lightweight on corporate devices and honor prefers-reduced-motion.
 */
export function AuditShowcasePanel() {
  const prefersReducedMotion = useReducedMotion();

  return (
    <aside
      aria-label="Ledgewise live verification showcase"
      className="relative hidden flex-col justify-between overflow-hidden bg-[#0B1F3A] p-10 pt-20 text-white lg:flex xl:p-14 xl:pt-20"
    >
      {/* Subtle architectural ledger grid (~6% opacity) */}
      <div
        aria-hidden="true"
        className="pointer-events-none absolute inset-0 bg-[linear-gradient(to_right,rgba(148,163,184,0.06)_1px,transparent_1px),linear-gradient(to_bottom,rgba(148,163,184,0.06)_1px,transparent_1px)] bg-[size:44px_44px]"
      />

      {/* Slow drifting teal & trust-blue ambient layers (24-34s, GPU transform/opacity only) */}
      <motion.div
        aria-hidden="true"
        animate={
          prefersReducedMotion
            ? undefined
            : {
                x: [0, 24, 0],
                y: [0, 18, 0],
                opacity: [0.16, 0.22, 0.16],
              }
        }
        transition={{ duration: 28, repeat: Infinity, ease: "easeInOut" }}
        className="pointer-events-none absolute -right-28 -top-28 h-[28rem] w-[28rem] rounded-full bg-[#0F766E]/25 blur-3xl"
      />

      <motion.div
        aria-hidden="true"
        animate={
          prefersReducedMotion
            ? undefined
            : {
                x: [0, -20, 0],
                y: [0, -24, 0],
                opacity: [0.14, 0.2, 0.14],
              }
        }
        transition={{ duration: 34, repeat: Infinity, ease: "easeInOut" }}
        className="pointer-events-none absolute -bottom-32 -left-24 h-[26rem] w-[26rem] rounded-full bg-[#2563EB]/20 blur-3xl"
      />

      {/* Top Institutional Status Strip */}
      <div className="relative z-10 flex items-center justify-between border-b border-white/10 pb-4">
        <div className="inline-flex items-center gap-2 text-xs font-semibold tracking-wide text-slate-200">
          <ShieldCheck className="h-4 w-4 text-[#14B8A6]" />
          <span>Institutional AP Verification</span>
        </div>
        <div className="flex items-center gap-1.5 text-xs font-medium text-slate-400">
          <Lock className="h-3.5 w-3.5 text-[#3B82F6]" />
          <span>Encrypted Ledger Controls</span>
        </div>
      </div>

      {/* Center Hero & Live Verification Feed */}
      <div className="relative z-10 my-auto space-y-7 py-8">
        <div className="space-y-3">
          <h2 className="text-3xl font-bold leading-tight tracking-tight text-white xl:text-[34px]">
            Every invoice verified before it touches your ledger.
          </h2>
          <p className="max-w-lg text-sm leading-relaxed text-slate-300">
            Ledgewise cross-checks line items, tax math, and duplicate bills across
            two independent AI readers—then reconciles approved entries directly into
            your accounting stack.
          </p>
        </div>

        <InvoiceAuditFeed />

        <div className="flex flex-wrap gap-2 pt-1">
          {CAPABILITY_PILLS.map((pill) => (
            <span
              key={pill}
              className="inline-flex items-center gap-1.5 rounded-md border border-white/10 bg-white/[0.04] px-2.5 py-1 text-xs font-medium text-slate-200"
            >
              <CheckCircle2 className="h-3.5 w-3.5 text-[#14B8A6]" />
              <span>{pill}</span>
            </span>
          ))}
        </div>
      </div>

      {/* Footer Ecosystem Strip */}
      <div className="relative z-10 flex flex-wrap items-center justify-between gap-3 border-t border-white/10 pt-5 text-xs text-slate-400">
        <span>Connected Ecosystem</span>
        <div className="flex flex-wrap items-center gap-4 font-medium text-slate-300">
          <span>Xero</span>
          <span>QuickBooks</span>
          <span>Google Sheets</span>
          <span>Slack</span>
          <span>Dropbox</span>
        </div>
      </div>
    </aside>
  );
}
