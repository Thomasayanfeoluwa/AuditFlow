import { useEffect, useRef, useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import {
  FileText,
  History,
  MessageSquarePlus,
  Paperclip,
  Send,
  Sparkles,
  X,
} from "lucide-react";
import {
  ApiError,
  ChatThreadSummary,
  User,
  cancelChatAction,
  confirmChatAction,
  createChatThread,
  fetchChatThread,
  fetchChatThreads,
  streamChatMessage,
  submitChatFeedback,
} from "../api/client";
import { ChatMessageItem, ChatThread } from "../components/ChatThread";
import { useAutoDismiss } from "../hooks/useAutoDismiss";

interface ChatProps {
  user: User;
}

const SUGGESTED_PROMPTS = [
  "Why was this document flagged?",
  "What is our total spend by supplier?",
  "List invoices that currently need review",
];

export function Chat({ user }: ChatProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const contextRecordId = searchParams.get("recordId");

  const [threads, setThreads] = useState<ChatThreadSummary[]>([]);
  const [activeThreadId, setActiveThreadId] = useState<string | null>(null);
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);
  const [input, setInput] = useState("");
  const [attachedFile, setAttachedFile] = useState<File | null>(null);
  const [isSending, setIsSending] = useState(false);
  const {
    message: errorBanner,
    show: showErrorBanner,
    clear: clearErrorBanner,
  } = useAutoDismiss<string>();
  const [busyActionId, setBusyActionId] = useState<string | null>(null);
  const [actionErrors, setActionErrors] = useState<Record<string, string>>({});
  const [confirmedNotice, setConfirmedNotice] = useState<string | null>(null);

  const fileInputRef = useRef<HTMLInputElement | null>(null);
  const textareaRef = useRef<HTMLTextAreaElement | null>(null);
  const abortRef = useRef<(() => void) | null>(null);
  const bottomRef = useRef<HTMLDivElement | null>(null);

  const loadThreadList = async () => {
    try {
      const list = await fetchChatThreads();
      setThreads(list);
    } catch {
      // Non-blocking on initial render
    }
  };

  useEffect(() => {
    void loadThreadList();
    return () => {
      abortRef.current?.();
    };
  }, []);

  useEffect(() => {
    bottomRef.current?.scrollIntoView({ behavior: "smooth" });
  }, [messages]);

  useEffect(() => {
    const el = textareaRef.current;
    if (!el) return;
    el.style.height = "auto";
    el.style.height = `${Math.min(el.scrollHeight, 160)}px`;
  }, [input]);

  const handleSelectThread = async (threadId: string) => {
    abortRef.current?.();
    clearErrorBanner();
    setConfirmedNotice(null);
    try {
      const detail = await fetchChatThread(threadId);
      setActiveThreadId(detail.id);
      setMessages(
        detail.messages.map((m) => ({
          id: m.id,
          role: m.role,
          content: m.content,
          citations: m.citations?.map((c) => ({
            label: c.label,
            recordId: c.recordId,
          })),
          proposedAction: m.proposed_action ?? undefined,
          feedback: m.feedback ?? undefined,
        }))
      );
    } catch (err) {
      showErrorBanner(
        err instanceof Error ? err.message : "Could not load conversation."
      );
    }
  };

  const handleNewThread = () => {
    abortRef.current?.();
    setActiveThreadId(null);
    setMessages([]);
    setAttachedFile(null);
    clearErrorBanner();
    setConfirmedNotice(null);
    setIsSending(false);
  };

  const handleSend = async (textToSend?: string) => {
    const content = (textToSend ?? input).trim();
    if ((!content && !attachedFile) || isSending) return;

    clearErrorBanner();
    setConfirmedNotice(null);
    setIsSending(true);

    let tid = activeThreadId;
    try {
      if (!tid) {
        const created = await createChatThread({
          record_id: contextRecordId,
        });
        tid = created.id;
        setActiveThreadId(tid);
      }
    } catch (err) {
      showErrorBanner(
        err instanceof Error ? err.message : "Could not start chat thread."
      );
      setIsSending(false);
      return;
    }

    const fileToSend = attachedFile;
    const displayText =
      content || `Attached file: ${fileToSend?.name ?? "document"}`;
    const userMsgId = crypto.randomUUID();
    const assistantTempId = crypto.randomUUID();

    setMessages((prev) => [
      ...prev,
      { id: userMsgId, role: "user", content: displayText },
      {
        id: assistantTempId,
        role: "assistant",
        content: "",
        toolStatus: "Thinking...",
        isStreaming: true,
      },
    ]);

    if (!textToSend) setInput("");
    setAttachedFile(null);

    abortRef.current = streamChatMessage(
      tid,
      { message: displayText, file: fileToSend },
      {
        onStatus: (statusText) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantTempId ? { ...m, toolStatus: statusText } : m
            )
          );
        },
        onCitation: (cit) => {
          setMessages((prev) =>
            prev.map((m) => {
              if (m.id !== assistantTempId) return m;
              const existing = m.citations || [];
              if (existing.some((c) => c.label === cit.label)) return m;
              return {
                ...m,
                citations: [
                  ...existing,
                  { label: cit.label, recordId: cit.recordId },
                ],
              };
            })
          );
        },
        onAction: (action) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantTempId ? { ...m, proposedAction: action } : m
            )
          );
        },
        onDelta: (chunk) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantTempId
                ? { ...m, toolStatus: undefined, content: m.content + chunk }
                : m
            )
          );
        },
        onDone: (done) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantTempId
                ? {
                    ...m,
                    id: done.assistant_message_id || assistantTempId,
                    content: done.content || m.content,
                    toolStatus: undefined,
                    isStreaming: false,
                    citations:
                      done.citations?.length > 0
                        ? done.citations.map((c) => ({
                            label: c.label,
                            recordId: c.recordId,
                          }))
                        : m.citations,
                    proposedAction:
                      done.proposed_actions?.[0] ?? m.proposedAction,
                  }
                : m
            )
          );
          setIsSending(false);
          void loadThreadList();
        },
        onError: (err) => {
          setMessages((prev) =>
            prev.map((m) =>
              m.id === assistantTempId
                ? {
                    ...m,
                    toolStatus: undefined,
                    isStreaming: false,
                    content:
                      m.content ||
                      `Unable to complete request: ${err.message}`,
                  }
                : m
            )
          );
          showErrorBanner(err.message);
          setIsSending(false);
        },
      }
    );
  };

  const handleConfirmAction = async (actionId: string) => {
    setBusyActionId(actionId);
    setActionErrors((prev) => {
      const next = { ...prev };
      delete next[actionId];
      return next;
    });
    try {
      const res = await confirmChatAction(actionId);
      setMessages((prev) =>
        prev.map((m) =>
          m.proposedAction?.id === actionId
            ? { ...m, proposedAction: res.action }
            : m
        )
      );
      if (res.record_id && res.record_status) {
        setConfirmedNotice(
          `Confirmed! Record ${res.record_id.slice(0, 8)} is now "${res.record_status}".`
        );
      }
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Could not confirm action.";
      setActionErrors((prev) => ({ ...prev, [actionId]: msg }));
      if (err instanceof ApiError && err.status === 410) {
        setMessages((prev) =>
          prev.map((m) =>
            m.proposedAction?.id === actionId && m.proposedAction
              ? {
                  ...m,
                  proposedAction: { ...m.proposedAction, status: "expired" },
                }
              : m
          )
        );
      }
    } finally {
      setBusyActionId(null);
    }
  };

  const handleCancelAction = async (actionId: string) => {
    setBusyActionId(actionId);
    try {
      const res = await cancelChatAction(actionId);
      setMessages((prev) =>
        prev.map((m) =>
          m.proposedAction?.id === actionId
            ? { ...m, proposedAction: res.action }
            : m
        )
      );
    } catch (err) {
      const msg =
        err instanceof Error ? err.message : "Could not cancel action.";
      setActionErrors((prev) => ({ ...prev, [actionId]: msg }));
    } finally {
      setBusyActionId(null);
    }
  };

  const handleFeedback = async (messageId: string, vote: "up" | "down") => {
    setMessages((prev) =>
      prev.map((m) => (m.id === messageId ? { ...m, feedback: vote } : m))
    );
    try {
      await submitChatFeedback(messageId, vote);
    } catch {
      // Non-fatal if user clicked feedback on an unsaved/error message
    }
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-8rem)] max-w-6xl gap-4">
      {/* Thread Sidebar */}
      <aside className="hidden w-64 shrink-0 flex-col rounded-2xl border border-slate-200 bg-white p-3 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E] md:flex">
        <button
          type="button"
          onClick={handleNewThread}
          className="mb-3 inline-flex items-center justify-center gap-1.5 rounded-xl bg-blue-700 px-3 py-2 text-xs font-semibold text-white hover:bg-blue-800 dark:bg-blue-600 dark:hover:bg-blue-500"
        >
          <MessageSquarePlus className="h-3.5 w-3.5" />
          <span>New conversation</span>
        </button>

        <div className="mb-2 flex items-center gap-1.5 px-1 text-[11px] font-semibold uppercase tracking-wide text-slate-400">
          <History className="h-3 w-3" />
          <span>Recent threads</span>
        </div>

        <div className="flex-1 space-y-1 overflow-y-auto">
          {threads.length === 0 ? (
            <p className="px-2 py-4 text-xs text-slate-400">
              No saved conversations yet.
            </p>
          ) : (
            threads.map((t) => (
              <button
                key={t.id}
                type="button"
                onClick={() => void handleSelectThread(t.id)}
                className={`w-full truncate rounded-lg px-2.5 py-2 text-left text-xs transition ${
                  activeThreadId === t.id
                    ? "bg-blue-50 font-semibold text-blue-800 dark:bg-blue-950/50 dark:text-blue-300"
                    : "text-slate-700 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-slate-800"
                }`}
              >
                {t.title}
              </button>
            ))
          )}
        </div>
      </aside>

      {/* Main Chat Panel */}
      <div className="flex min-w-0 flex-1 flex-col rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        {/* Header */}
        <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5 dark:border-[#1E3352]">
          <div className="flex items-center gap-2.5">
            <Sparkles className="h-5 w-5 text-blue-700 dark:text-blue-400" />
            <div>
              <h1 className="text-base font-bold text-slate-900 dark:text-white">
                Accounting Assistant
              </h1>
              <p className="text-xs text-slate-500 dark:text-slate-400">
                Role: {user.role}. Answers cite sources. Actions require confirmation.
              </p>
            </div>
          </div>

          <div className="flex items-center gap-2">
            {contextRecordId && (
              <span className="inline-flex items-center gap-1.5 rounded-full border border-blue-200 bg-blue-50 px-3 py-1 text-xs font-medium text-blue-800 dark:border-blue-800 dark:bg-blue-950/50 dark:text-blue-300">
                <FileText className="h-3.5 w-3.5" />
                <Link
                  to={`/review/${contextRecordId}`}
                  className="hover:underline"
                >
                  Context: {contextRecordId.slice(0, 8)}...
                </Link>
                <button
                  type="button"
                  onClick={() => setSearchParams({})}
                  className="ml-1 text-blue-600 hover:text-blue-900 dark:text-blue-400"
                  aria-label="Clear record context"
                >
                  ×
                </button>
              </span>
            )}

            <button
              type="button"
              onClick={handleNewThread}
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800 md:hidden"
            >
              <MessageSquarePlus className="h-3.5 w-3.5" />
              <span>New</span>
            </button>
          </div>
        </div>

        {(errorBanner || confirmedNotice) && (
          <div className="border-b border-slate-200 px-5 py-2 text-xs dark:border-[#1E3352]">
            {errorBanner && (
              <div className="text-rose-600 dark:text-rose-400">
                {errorBanner}
              </div>
            )}
            {confirmedNotice && (
              <div className="text-emerald-600 dark:text-emerald-400">
                {confirmedNotice}
              </div>
            )}
          </div>
        )}

        {/* Messages Area */}
        <div className="flex-1 overflow-y-auto bg-slate-50/70 p-5 dark:bg-[#071324]/50">
          <ChatThread
            messages={messages}
            onConfirmAction={handleConfirmAction}
            onCancelAction={handleCancelAction}
            onFeedback={handleFeedback}
            onCitationClick={(rid) => navigate(`/review/${rid}`)}
            busyActionId={busyActionId}
            actionErrors={actionErrors}
          />
          <div ref={bottomRef} />
        </div>

        {/* Suggested Prompts & Input */}
        <div className="border-t border-slate-200 p-4 dark:border-[#1E3352]">
          {messages.length === 0 && (
            <div className="mb-3 flex flex-wrap gap-2">
              {SUGGESTED_PROMPTS.map((p) => (
                <button
                  key={p}
                  type="button"
                  onClick={() => void handleSend(p)}
                  className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:border-blue-600 hover:bg-blue-50 dark:border-[#1E3352] dark:bg-slate-800 dark:text-slate-300"
                >
                  {p}
                </button>
              ))}
            </div>
          )}

          {attachedFile && (
            <div className="mb-2 inline-flex items-center gap-2 rounded-lg border border-blue-200 bg-blue-50 px-2.5 py-1 text-xs text-blue-800 dark:border-blue-800 dark:bg-blue-950/40 dark:text-blue-300">
              <FileText className="h-3.5 w-3.5" />
              <span>{attachedFile.name}</span>
              <button
                type="button"
                onClick={() => setAttachedFile(null)}
                aria-label="Remove attached file"
              >
                <X className="h-3.5 w-3.5" />
              </button>
            </div>
          )}

          <form
            onSubmit={(e) => {
              e.preventDefault();
              void handleSend();
            }}
            className="flex items-end gap-2"
          >
            <input
              ref={fileInputRef}
              type="file"
              className="hidden"
              accept=".pdf,.jpg,.jpeg,.png,.webp,.docx,.xlsx,.csv,.txt"
              onChange={(e) => {
                const f = e.target.files?.[0] || null;
                setAttachedFile(f);
                e.target.value = "";
              }}
            />
            <button
              type="button"
              onClick={() => fileInputRef.current?.click()}
              disabled={isSending}
              aria-label="Attach invoice file"
              className="inline-flex h-[42px] shrink-0 items-center justify-center rounded-xl border border-slate-300 px-3 text-slate-600 hover:bg-slate-50 disabled:opacity-50 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800"
            >
              <Paperclip className="h-4 w-4" />
            </button>
            <textarea
              ref={textareaRef}
              rows={1}
              value={input}
              onChange={(e) => setInput(e.target.value)}
              onKeyDown={(e) => {
                if (
                  e.key === "Enter" &&
                  !e.shiftKey &&
                  !e.nativeEvent.isComposing
                ) {
                  e.preventDefault();
                  void handleSend();
                }
              }}
              disabled={isSending}
              placeholder="Ask about your invoices, suppliers, flags, or request an action..."
              className="max-h-40 min-h-[42px] flex-1 resize-none overflow-y-auto whitespace-pre-wrap break-words rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm leading-5 text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:outline-none focus:ring-2 focus:ring-blue-700/15 disabled:opacity-60 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-blue-500"
            />
            <button
              type="submit"
              disabled={isSending || (!input.trim() && !attachedFile)}
              className="inline-flex h-[42px] shrink-0 items-center gap-1.5 rounded-xl bg-blue-700 px-5 text-sm font-semibold text-white hover:bg-blue-800 disabled:cursor-not-allowed disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
            >
              <Send className="h-4 w-4" />
              <span>{isSending ? "Streaming..." : "Send"}</span>
            </button>
          </form>
          <p className="mt-1.5 text-[11px] text-slate-400 dark:text-slate-500">
            Press <kbd className="rounded border border-slate-300 px-1 py-0.5 font-mono text-[10px] dark:border-slate-700">Enter</kbd> to send,{" "}
            <kbd className="rounded border border-slate-300 px-1 py-0.5 font-mono text-[10px] dark:border-slate-700">Shift + Enter</kbd> for a new line.
          </p>
        </div>
      </div>
    </div>
  );
}