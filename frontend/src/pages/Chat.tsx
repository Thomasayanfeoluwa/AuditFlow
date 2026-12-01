import { useState } from "react";
import { Link, useNavigate, useSearchParams } from "react-router-dom";
import { FileText, MessageSquarePlus, Send, Sparkles } from "lucide-react";
import { User } from "../api/client";
import { ChatMessageItem, ChatThread } from "../components/ChatThread";

interface ChatProps {
  user: User;
}

const SUGGESTED_PROMPTS = [
  "Why was this document flagged?",
  "What did we pay Acme in total?",
  "Propose approving the invoice for review",
];

export function Chat({ user }: ChatProps) {
  const [searchParams, setSearchParams] = useSearchParams();
  const navigate = useNavigate();
  const contextRecordId = searchParams.get("recordId");

  const [input, setInput] = useState("");
  const [messages, setMessages] = useState<ChatMessageItem[]>([]);

  const handleSend = (textToSend?: string) => {
    const content = (textToSend ?? input).trim();
    if (!content) return;

    const userMsg: ChatMessageItem = {
      id: crypto.randomUUID(),
      role: "user",
      content,
    };

    const wantsAction =
    /\b(?:approv(?:e|es|ed|ing)|reject(?:s|ed|ing)?)\b/i.test(content);

    const assistantMsg: ChatMessageItem = {
      id: crypto.randomUUID(),
      role: "assistant",
      toolStatus: contextRecordId
        ? `Inspecting record ${contextRecordId.slice(0, 8)}...`
        : "Checking your documents and records...",
      content: wantsAction
        ? `I have prepared a confirmation card for your request (${user.role} permissions apply). Nothing will run until you click Confirm.`
        : "Chat Assistant UI shell is active. Document search, database Q&A tools, and live streaming connect in the next phase.",
      citations: contextRecordId
        ? [{ label: `record ${contextRecordId.slice(0, 8)} p.1`, recordId: contextRecordId }]
        : undefined,
      proposedAction: wantsAction
        ? {
            id: crypto.randomUUID(),
            title: "Proposed Action: Review Decision",
            description:
              "Actions proposed in chat always wait for your explicit confirmation before changing any record.",
            targetRecord: contextRecordId || "Selected invoice",
            status: "pending",
          }
        : undefined,
    };

    setMessages((prev) => [...prev, userMsg, assistantMsg]);
    if (!textToSend) setInput("");
  };

  const handleConfirmAction = (actionId: string) => {
    setMessages((prev) =>
      prev.map((m) =>
        m.proposedAction?.id === actionId
          ? {
              ...m,
              proposedAction: { ...m.proposedAction, status: "confirmed" },
            }
          : m
      )
    );
  };

  const handleCancelAction = (actionId: string) => {
    setMessages((prev) =>
      prev.map((m) =>
        m.proposedAction?.id === actionId
          ? {
              ...m,
              proposedAction: { ...m.proposedAction, status: "cancelled" },
            }
          : m
      )
    );
  };

  const handleFeedback = (messageId: string, vote: "up" | "down") => {
    setMessages((prev) =>
      prev.map((m) => (m.id === messageId ? { ...m, feedback: vote } : m))
    );
  };

  return (
    <div className="mx-auto flex h-[calc(100vh-8rem)] max-w-4xl flex-col rounded-2xl border border-slate-200 bg-white shadow-sm dark:border-slate-800 dark:bg-slate-900">
      {/* Header */}
      <div className="flex flex-wrap items-center justify-between gap-3 border-b border-slate-200 px-5 py-3.5 dark:border-slate-800">
        <div className="flex items-center gap-2.5">
          <Sparkles className="h-5 w-5 text-indigo-600 dark:text-indigo-400" />
          <div>
            <h1 className="text-base font-bold text-slate-900 dark:text-white">
              AuditFlow Assistant
            </h1>
            <p className="text-xs text-slate-500 dark:text-slate-400">
              Answers cite sources. Actions require confirmation.
            </p>
          </div>
        </div>

        <div className="flex items-center gap-2">
          {contextRecordId && (
            <span className="inline-flex items-center gap-1.5 rounded-full border border-indigo-200 bg-indigo-50 px-3 py-1 text-xs font-medium text-indigo-700 dark:border-indigo-800 dark:bg-indigo-950/50 dark:text-indigo-300">
              <FileText className="h-3.5 w-3.5" />
              <Link to={`/review/${contextRecordId}`} className="hover:underline">
                Context: {contextRecordId.slice(0, 8)}...
              </Link>
              <button
                type="button"
                onClick={() => setSearchParams({})}
                className="ml-1 text-indigo-500 hover:text-indigo-800"
                aria-label="Clear record context"
              >
                ×
              </button>
            </span>
          )}

          <button
            type="button"
            onClick={() => setMessages([])}
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 px-3 py-1.5 text-xs font-medium text-slate-700 hover:bg-slate-50 dark:border-slate-700 dark:text-slate-300 dark:hover:bg-slate-800"
          >
            <MessageSquarePlus className="h-3.5 w-3.5" />
            <span>New thread</span>
          </button>
        </div>
      </div>

      {/* Messages Area */}
      <div className="flex-1 overflow-y-auto bg-slate-50/60 p-5 dark:bg-slate-950/50">
        <ChatThread
          messages={messages}
          onConfirmAction={handleConfirmAction}
          onCancelAction={handleCancelAction}
          onFeedback={handleFeedback}
          onCitationClick={(rid) => navigate(`/review/${rid}`)}
        />
      </div>

      {/* Suggested Prompts & Input */}
      <div className="border-t border-slate-200 p-4 dark:border-slate-800">
        {messages.length === 0 && (
          <div className="mb-3 flex flex-wrap gap-2">
            {SUGGESTED_PROMPTS.map((p) => (
              <button
                key={p}
                type="button"
                onClick={() => handleSend(p)}
                className="rounded-full border border-slate-200 bg-slate-50 px-3 py-1 text-xs font-medium text-slate-700 hover:border-indigo-300 hover:bg-indigo-50 dark:border-slate-700 dark:bg-slate-800 dark:text-slate-300"
              >
                {p}
              </button>
            ))}
          </div>
        )}

        <form
          onSubmit={(e) => {
            e.preventDefault();
            handleSend();
          }}
          className="flex gap-2"
        >
          <input
            type="text"
            value={input}
            onChange={(e) => setInput(e.target.value)}
            placeholder="Ask about your invoices, vendors, flags, or request an action..."
            className="flex-1 rounded-xl border border-slate-300 bg-white px-4 py-2.5 text-sm text-slate-900 placeholder:text-slate-400 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
          />
          <button
            type="submit"
            className="inline-flex items-center gap-1.5 rounded-xl bg-indigo-600 px-5 py-2.5 text-sm font-semibold text-white hover:bg-indigo-700"
          >
            <Send className="h-4 w-4" />
            <span>Send</span>
          </button>
        </form>
      </div>
    </div>
  );
}