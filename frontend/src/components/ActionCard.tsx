import { Check, ShieldQuestion, X } from "lucide-react";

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
}

export function ActionCard({ action, onConfirm, onCancel }: ActionCardProps) {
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
            <div className="mt-1 text-[11px] font-mono text-zinc-500 dark:text-zinc-400">
              Record: {action.targetRecord}
            </div>
          )}

          {isPending ? (
            <div className="mt-3 flex items-center gap-2">
              <button
                type="button"
                onClick={() => onConfirm(action.id)}
                className="inline-flex items-center gap-1.5 rounded-lg bg-emerald-600 px-3 py-1.5 text-xs font-semibold text-white hover:bg-emerald-700"
              >
                <Check className="h-3.5 w-3.5" />
                Confirm
              </button>
              <button
                type="button"
                onClick={() => onCancel(action.id)}
                className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-300 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-50 dark:border-zinc-700 dark:bg-zinc-800 dark:text-zinc-200"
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