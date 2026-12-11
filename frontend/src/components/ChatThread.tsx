import { Fragment, ReactNode } from "react";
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

function renderInlineMarkdown(text: string, isUser: boolean): ReactNode[] {
  const tokenRe =
    /(`[^`]+`|\*\*\*[^*]+\*\*\*|\*\*[^*]+?\*\*|\*[^*\n]+?\*|\[[^\]]+\]\((?:https?:\/\/|\/)[^)]+\))/g;
  const nodes: ReactNode[] = [];
  let lastIndex = 0;
  let match: RegExpExecArray | null;
  let keyIdx = 0;

  while ((match = tokenRe.exec(text)) !== null) {
    if (match.index > lastIndex) {
      nodes.push(text.slice(lastIndex, match.index));
    }
    const tok = match[0];
    if (tok.startsWith("`") && tok.endsWith("`") && tok.length > 2) {
      nodes.push(
        <code
          key={keyIdx++}
          className={`rounded px-1 py-0.5 font-mono text-xs ${
            isUser
              ? "bg-indigo-500/40 text-white"
              : "bg-zinc-100 text-zinc-900 dark:bg-zinc-800 dark:text-zinc-100"
          }`}
        >
          {tok.slice(1, -1)}
        </code>
      );
    } else if (tok.startsWith("***") && tok.endsWith("***") && tok.length > 6) {
      nodes.push(
        <strong key={keyIdx++} className="font-semibold">
          <em>{tok.slice(3, -3)}</em>
        </strong>
      );
    } else if (tok.startsWith("**") && tok.endsWith("**") && tok.length > 4) {
      nodes.push(
        <strong key={keyIdx++} className="font-semibold">
          {renderInlineMarkdown(tok.slice(2, -2), isUser)}
        </strong>
      );
    } else if (tok.startsWith("*") && tok.endsWith("*") && tok.length > 2) {
      nodes.push(
        <em key={keyIdx++} className="italic">
          {tok.slice(1, -1)}
        </em>
      );
    } else if (tok.startsWith("[")) {
      const linkMatch = tok.match(/^\[([^\]]+)\]\(([^)]+)\)$/);
      if (linkMatch) {
        const [, label, href] = linkMatch;
        const isExternal = href.startsWith("http");
        nodes.push(
          <a
            key={keyIdx++}
            href={href}
            target={isExternal ? "_blank" : undefined}
            rel={isExternal ? "noopener noreferrer" : undefined}
            className="underline underline-offset-2 hover:opacity-80"
          >
            {label}
          </a>
        );
      } else {
        nodes.push(tok);
      }
    } else {
      nodes.push(tok);
    }
    lastIndex = tokenRe.lastIndex;
  }

  if (lastIndex < text.length) {
    nodes.push(text.slice(lastIndex));
  }
  return nodes;
}

function renderFormattedContent(text: string, isUser: boolean): ReactNode {
  if (!text) return null;
  if (isUser) {
    return text;
  }

  const lines = text.split(/\r?\n/);
  return (
    <div className="space-y-1.5">
      {lines.map((rawLine, idx) => {
        const line = rawLine.trimEnd();
        const trimmed = line.trim();

        if (!trimmed) {
          return <div key={idx} className="h-1" />;
        }
        if (/^(---|\*\*\*|___)$/.test(trimmed)) {
          return (
            <hr
              key={idx}
              className="my-2 border-zinc-200 dark:border-zinc-700"
            />
          );
        }
        const headingMatch = trimmed.match(/^#{1,4}\s+(.+)$/);
        if (headingMatch) {
          return (
            <div
              key={idx}
              className="pt-1 font-semibold text-zinc-900 dark:text-white"
            >
              {renderInlineMarkdown(headingMatch[1], false)}
            </div>
          );
        }
        const quoteMatch = trimmed.match(/^>\s?(.*)$/);
        if (quoteMatch) {
          return (
            <blockquote
              key={idx}
              className="border-l-2 border-indigo-400 pl-3 text-zinc-700 dark:text-zinc-300"
            >
              {renderInlineMarkdown(quoteMatch[1], false)}
            </blockquote>
          );
        }
        const bulletMatch = line.match(/^\s*[-*\u2022]\s+(.+)$/);
        if (bulletMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="mt-0.5 select-none text-zinc-400">&bull;</span>
              <span className="min-w-0 flex-1">
                {renderInlineMarkdown(bulletMatch[1], false)}
              </span>
            </div>
          );
        }
        const numMatch = line.match(/^\s*(\d+\.)\s+(.+)$/);
        if (numMatch) {
          return (
            <div key={idx} className="flex items-start gap-2 pl-1">
              <span className="shrink-0 font-medium text-zinc-500 dark:text-zinc-400">
                {numMatch[1]}
              </span>
              <span className="min-w-0 flex-1">
                {renderInlineMarkdown(numMatch[2], false)}
              </span>
            </div>
          );
        }
        return (
          <Fragment key={idx}>
            <div>{renderInlineMarkdown(line, false)}</div>
          </Fragment>
        );
      })}
    </div>
  );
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
            className={`flex min-w-0 ${isUser ? "justify-end" : "justify-start"}`}
          >
            <div
              className={`min-w-0 max-w-[85%] rounded-2xl px-4 py-3 text-sm sm:max-w-2xl ${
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

              <div className="whitespace-pre-wrap break-words [overflow-wrap:anywhere] leading-relaxed">
                {renderFormattedContent(msg.content, isUser)}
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
