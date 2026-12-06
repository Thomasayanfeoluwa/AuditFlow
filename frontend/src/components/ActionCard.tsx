import { AlertCircle, Check, ShieldQuestion, X } from "lucide-react";

export interface ProposedAction {
  id: string;
  title: string;
  description: string;
  targetRecord?: string;
  status: "pending" | "confirmed" | "cancelled" | "expired";
}

interface ActionCardProps {
  action: ProposedAction;
  onConfirm: (id: string) => void;
  onCancel: (id: string) => void;
  busy?: boolean;
  error?: string | null;
}

export function ActionCard({
  action,
  onConfirm,
  onCancel,
  busy = false,
  error = null,
}: ActionCardProps) {
  const isPending = action.status === "pending";

  return (
    <div className="my-2 rounded-xl border border-amber-300 bg-amber-50/70 p-3.5 shadow-sm dark:border-amber-800 dark:bg-amber-950/30">
      <div className="flex items-start gap-2.5">
        <ShieldQuestion className="mt-0.5 h-5 w-5 shrink-0 text-amber-600 dark:text-amber-400" />
        <div className="min-w-0 flex-1">
          <div className="text-sm font-semibold text-zinc-900 dark:text-white">
            {action.title}
          </div>
          <p className="mt-0.5 text-xs text-zinc-700 dark:text-zinc-300">
            {action.description}
          </p>
          {action.targetRecord && (
            <div className="mt-1 font-mono text-[11px] text-zinc-500 dark:text-zinc-400">
              Record: {action.targetRecord}
            </div>
          )}

          {error && (
            <div className="mt-2 flex items-start gap-1.5 rounded-lg border border-rose-200 bg-rose-50 px-2.5 py-1.5 text-xs text-rose-700 dark:border-rose-800 dark:bg-rose-950/40 dark:text-rose-300">
              <AlertCircle className="mt-0.5 h-3.5 w-3.5 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          {isPending ? (
            <div className="mt-3 flex items-center gap-2">
              <button
                type="button"
                disabled={busy}
                onClick={() => onConfirm(action.id)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700 disabled:cursor-not-allowed disabled:opacity-50"
              >
                <Check className="h-3.5 w-3.5" />
                {busy ? "Working..." : "Confirm"}
              </button>
              <button
                type="button"
                disabled={busy}
                onClick={() => onCancel(action.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 disabled:cursor-not-allowed disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
              >
                <X className="h-3.5 w-3.5" />
                Cancel
              </button>
            </div>
          ) : (
            <div className="mt-2 text-xs font-semibold uppercase tracking-wide text-zinc-600 dark:text-zinc-400">
              Status: {action.status}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}