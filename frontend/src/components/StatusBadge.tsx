import {
  AlertOctagon,
  AlertTriangle,
  Ban,
  CheckCircle2,
  Clock,
  Loader2,
  SkipForward,
  UserCheck,
} from "lucide-react";

interface StatusConfig {
  label: string;
  classes: string;
  Icon: typeof CheckCircle2;
  spin?: boolean;
}

const STATUS_MAP: Record<string, StatusConfig> = {
  auto_approved: {
    label: "Approved automatically",
    classes:
      "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    Icon: CheckCircle2,
  },
  approved: {
    label: "Approved",
    classes:
      "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    Icon: CheckCircle2,
  },
  finished: {
    label: "Done",
    classes:
      "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    Icon: CheckCircle2,
  },
  passed: {
    label: "Passed",
    classes:
      "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    Icon: CheckCircle2,
  },
  completed: {
    label: "Completed",
    classes:
      "bg-emerald-100 text-emerald-800 border-emerald-200 dark:bg-emerald-950/60 dark:text-emerald-300 dark:border-emerald-800",
    Icon: CheckCircle2,
  },
  needs_review_note: {
    label: "Needs attention (Note)",
    classes:
      "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800",
    Icon: AlertTriangle,
  },
  note: {
    label: "Note",
    classes:
      "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800",
    Icon: AlertTriangle,
  },
  needs_review: {
    label: "Needs your review",
    classes:
      "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800",
    Icon: AlertOctagon,
  },
  blocked: {
    label: "Blocked (Duplicate)",
    classes:
      "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800",
    Icon: AlertOctagon,
  },
  failed: {
    label: "Failed",
    classes:
      "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800",
    Icon: AlertOctagon,
  },
  flagged: {
    label: "Flagged",
    classes:
      "bg-rose-100 text-rose-800 border-rose-200 dark:bg-rose-950/60 dark:text-rose-300 dark:border-rose-800",
    Icon: AlertOctagon,
  },
  processing: {
    label: "Running",
    classes:
      "bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800",
    Icon: Loader2,
    spin: true,
  },
  started: {
    label: "Running",
    classes:
      "bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800",
    Icon: Loader2,
    spin: true,
  },
  running: {
    label: "Running",
    classes:
      "bg-sky-100 text-sky-800 border-sky-200 dark:bg-sky-950/60 dark:text-sky-300 dark:border-sky-800",
    Icon: Loader2,
    spin: true,
  },
  waiting_human: {
    label: "Waiting for person",
    classes:
      "bg-amber-100 text-amber-800 border-amber-200 dark:bg-amber-950/60 dark:text-amber-300 dark:border-amber-800",
    Icon: UserCheck,
  },
  pending: {
    label: "Waiting",
    classes:
      "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    Icon: Clock,
  },
  waiting: {
    label: "Waiting",
    classes:
      "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    Icon: Clock,
  },
  skipped: {
    label: "Skipped",
    classes:
      "bg-slate-100 text-slate-600 border-slate-200 dark:bg-slate-800 dark:text-slate-400 dark:border-slate-700",
    Icon: SkipForward,
  },
  rejected: {
    label: "Rejected",
    classes:
      "bg-slate-200 text-slate-800 border-slate-300 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    Icon: Ban,
  },
};

export function StatusBadge({ status }: { status: string }) {
  const key = status.toLowerCase();
  const cfg = STATUS_MAP[key] || {
    label: status.replace(/_/g, " "),
    classes:
      "bg-slate-100 text-slate-700 border-slate-200 dark:bg-slate-800 dark:text-slate-300 dark:border-slate-700",
    Icon: Clock,
  };
  const { Icon } = cfg;

  return (
    <span
      className={`inline-flex items-center gap-1.5 rounded-full border px-2.5 py-0.5 text-xs font-medium ${cfg.classes}`}
    >
      <Icon className={`h-3.5 w-3.5 shrink-0 ${cfg.spin ? "animate-spin" : ""}`} />
      <span>{cfg.label}</span>
    </span>
  );
}