import { FileText, ThumbsDown, ThumbsUp } from "lucide-react";
import { ActionCard, ProposedAction } from "./ActionCard";

export interface ChatMessageItem {
  id: string;
  role: "user" | "assistant";
  content: string;
  citations?: Array<{ label: string; recordId?: string }>;
  toolStatus?: string;
  proposedAction?: ProposedAction;
  feedback?: "up" | "down";
  isStreaming?: boolean;
}

interface ChatThreadProps {
  messages: ChatMessageItem[];
  onConfirmAction: (actionId: string) => void;
  onCancelAction: (actionId: string) => void;
  onFeedback: (messageId: string, vote: "up" | "down") => void;
  onCitationClick?: (recordId: string) => void;
  busyActionId?: string | null;
  actionErrors?: Record<string, string>;
}

function renderFormattedContent(text: string) {
  const parts = text.split(/(\*\*[^*]+\*\*|`[^`]+`)/g);
  return parts.map((part, idx) => {
    if (part.startsWith("**") && part.endsWith("**") && part.length > 4) {
      return (
        <strong key={idx} className="font-semibold">
          {part.slice(2, -2)}
        </strong>
      );
    }
    if (part.startsWith("`") && part.endsWith("`") && part.length > 2) {
      return (
        <code
          key={idx}
          className="rounded bg-zinc-100 px-1 py-0.5 font-mono text-xs dark:bg-zinc-800"
        >
          {part.slice(1, -1)}
        </code>
      );
    }
    return part;
  });
}

export function ChatThread({
  messages,
  onConfirmAction,
  onCancelAction,
  onFeedback,
  onCitationClick,
  busyActionId = null,
  actionErrors = {},
}: ChatThreadProps) {
  if (messages.length === 0) {
    return (
      <div className="flex h-64 flex-col items-center justify-center text-center text-sm text-zinc-500 dark:text-zinc-400">
        <p className="font-medium text-zinc-700 dark:text-zinc-300">
          Ask a question about your invoices or system data
        </p>
        <p className="mt-1 max-w-md text-xs">
          Answers from documents include page citations. Any requested action
          requires your confirmation before running.
        </p>
      </div>
    );
  }

  return (
    <div className="space-y-4">
      {messages.map((msg) => {
        const isUser = msg.role === "user";
        return (
          <div
            key={msg.id}
            className={`flex ${isUser ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`max-w-2xl rounded-2xl px-4 py-3 text-sm ${
                isUser
                  ? "bg-indigo-600 text-white"
                  : "border border-zinc-200 bg-white text-zinc-800 shadow-sm dark:border-zinc-800 dark:bg-[#111113] dark:text-zinc-200"
              }`}
            >
              {msg.toolStatus && (
                <div className="mb-1.5 text-xs italic text-indigo-600 dark:text-indigo-400">
                  {msg.toolStatus}
                </div>
              )}

              <div className="whitespace-pre-wrap leading-relaxed">
                {renderFormattedContent(msg.content)}
                {msg.isStreaming && (
                  <span className="ml-1 inline-block h-3.5 w-1.5 animate-pulse bg-indigo-500 align-middle" />
                )}
              </div>

              {msg.citations && msg.citations.length > 0 && (
                <div className="mt-2.5 flex flex-wrap gap-1.5">
                  {msg.citations.map((cit, idx) => (
                    <button
                      key={idx}
                      type="button"
                      onClick={() =>
                        cit.recordId && onCitationClick?.(cit.recordId)
                      }
                      className="inline-flex items-center gap-1 rounded-md border border-indigo-200 bg-indigo-50 px-2 py-0.5 text-xs font-medium text-indigo-700 hover:bg-indigo-100 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300"
                    >
                      <FileText className="h-3 w-3" />
                      <span>{cit.label}</span>
                    </button>
                  ))}
                </div>
              )}

              {msg.proposedAction && (
                <ActionCard
                  action={msg.proposedAction}
                  onConfirm={onConfirmAction}
                  onCancel={onCancelAction}
                  busy={busyActionId === msg.proposedAction.id}
                  error={actionErrors[msg.proposedAction.id] ?? null}
                />
              )}

              {!isUser && !msg.isStreaming && (
                <div className="mt-2 flex items-center gap-2 border-t border-zinc-100 pt-2 dark:border-zinc-800">
                  <button
                    type="button"
                    aria-label="Helpful answer"
                    onClick={() => onFeedback(msg.id, "up")}
                    className={`rounded p-1 hover:bg-zinc-100 dark:hover:bg-zinc-800 ${
                      msg.feedback === "up"
                        ? "text-emerald-600"
                        : "text-zinc-400"
                    }`}
                  >
                    <ThumbsUp className="h-3.5 w-3.5" />
                  </button>
                  <button
                    type="button"
                    aria-label="Unhelpful answer"
                    onClick={() => onFeedback(msg.id, "down")}
                    className={`rounded p-1 hover:bg-zinc-100 dark:hover:bg-zinc-800 ${
                      msg.feedback === "down"
                        ? "text-rose-600"
                        : "text-zinc-400"
                    }`}
                  >
                    <ThumbsDown className="h-3.5 w-3.5" />
                  </button>
                </div>
              )}
            </div>
          </div>
        );
      })}
    </div>
  );
}