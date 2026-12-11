import { useMemo, useState } from "react";
import { Link } from "react-router-dom";
import {
  AlertTriangle,
  BookOpen,
  CheckCircle2,
  ChevronDown,
  ChevronRight,
  Download,
  FileUp,
  HelpCircle,
  MessageSquare,
  Plug,
  Search,
  ShieldCheck,
} from "lucide-react";
import { User } from "../api/client";

interface HelpProps {
  user: User;
}

type GroupKey =
  | "all"
  | "start"
  | "upload"
  | "rules"
  | "review"
  | "connectors"
  | "chat_exports"
  | "safety";

interface HelpItem {
  id: string;
  question: string;
  answer: string;
  whatToDo?: string;
  badge?: { label: string; tone: "hard" | "soft" | "info" };
}

interface HelpGroup {
  key: Exclude<GroupKey, "all">;
  title: string;
  subtitle: string;
  Icon: typeof HelpCircle;
  items: HelpItem[];
}

const HELP_GROUPS: HelpGroup[] = [
  {
    key: "start",
    title: "Getting Started & Page Guide",
    subtitle: "What Ledgewise does and what each screen in the left menu is for.",
    Icon: BookOpen,
    items: [
      {
        id: "start-what",
        question: "What does Ledgewise do in simple terms?",
        answer:
          "Ledgewise reads your invoices automatically, double-checks the numbers and dates using strict computer rules plus a second independent AI reader, sends only doubtful documents to a human reviewer, and delivers approved records to your accounting and team tools.",
        whatToDo:
          "Start on the Inbox page to drop in an invoice PDF, photo, Word file, or spreadsheet.",
      },
      {
        id: "start-pages",
        question: "What does each screen in the sidebar do?",
        answer:
          "Inbox: upload single files or batches and see live status. Review Queue: inspect flagged invoices side-by-side with the document, fix fields, or Approve/Reject/Modify. Pipeline: watch each step an invoice went through. Assistant: ask questions about documents or spending and propose actions with confirmation cards. Dashboard: view accuracy KPIs and generate charts. Exports: download PDF evidence packs, Excel, CSV, JSON, and reports. Settings (Admin): manage team members, connected apps, and limits. Audit Trail (Admin): searchable permanent log of every action.",
      },
      {
        id: "start-statuses",
        question: "What do the status badges mean?",
        answer:
          "Auto-approved: all checks passed and both AI readers agreed, so it saved automatically. Approved: checked and approved by a human reviewer. Needs your review: a check failed or the two readers disagreed — a person must review it. Needs attention: only a soft note fired (such as a new supplier or unusual amount); you can approve after writing a reason. Blocked: an exact duplicate of an earlier invoice was detected. Rejected: refused by a reviewer with a reason (nothing is delivered). Pending / Processing: currently being read and checked.",
      },
      {
        id: "start-dashes",
        question: "Why do Supplier, Invoice #, or Total sometimes show '—' in Inbox?",
        answer:
          "Inbox only displays real values extracted from the document or saved by a reviewer — it never guesses or invents numbers. If a file is not an invoice (like a plain notes file), was unreadable, or extraction did not find those fields, '—' is shown until someone fills them in on the Review screen.",
        whatToDo: "Click Review on that row to inspect the original file and enter or verify the missing fields.",
      },
    ],
  },
  {
    key: "upload",
    title: "Uploading Files & Supported Formats",
    subtitle: "Which files work, size limits, and how batch uploads behave.",
    Icon: FileUp,
    items: [
      {
        id: "upload-formats",
        question: "Which file types and sizes can I upload?",
        answer:
          "You can upload PDFs (up to 100 pages), phone photos or screenshots (PNG, JPG, WEBP), Word files (.docx), Excel spreadsheets (.xlsx), CSV files, and plain text (.txt), up to 25 MB per file. Spreadsheets and CSVs map columns automatically before running the exact same safety rules.",
      },
      {
        id: "upload-unsupported",
        question: "What files are NOT supported?",
        answer:
          "Version 1 handles one English invoice per file. Handwriting, password-protected files, and legacy .doc or .xls files are not supported. If a photo is too blurry or has too little readable text, it is safely sent to a human reviewer.",
      },
      {
        id: "upload-duplicate-file",
        question: "Why was my file rejected right at upload as a duplicate?",
        answer:
          "Ledgewise checks every uploaded file's digital fingerprint (SHA-256 hash). If the exact same file was already uploaded to your workspace, it is stopped immediately at the door so you never process or pay for the same file twice.",
      },
      {
        id: "upload-batch",
        question: "How do batch uploads work?",
        answer:
          "Drag and drop multiple files at once onto Inbox. Ledgewise creates a batch summary showing how many were auto-approved, need review, or are still processing. Once reviewed, Reviewers and Admins can export all approved records from that batch in one CSV, Excel, or JSON file.",
      },
    ],
  },
  {
    key: "rules",
    title: "Safety Checks (Rules R1–R15)",
    subtitle:
      "Plain-English explanation of every computer check. Hard rules must be fixed before approval; Soft notes can be approved with a written reason.",
    Icon: AlertTriangle,
    items: [
      {
        id: "rule-r1",
        question: "R1 — Missing required field",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "Vendor (supplier), invoice number, invoice date, currency, and total must all be present.",
        whatToDo: "Open Review, check the document on the left, and fill in any missing field.",
      },
      {
        id: "rule-r2",
        question: "R2 — Invalid, very old, or future date",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "The invoice date must be a real calendar date and within the allowed past/future limits configured for your workspace.",
        whatToDo:
          "Confirm you used the Invoice Date — not the Due Date or Order Date — and correct it if needed.",
      },
      {
        id: "rule-r3",
        question: "R3 — Negative total or possible credit note",
        badge: { label: "Soft note", tone: "soft" },
        answer:
          "Amounts must be valid numbers. A negative total is flagged as a possible credit note so it is not treated like a normal bill by mistake.",
        whatToDo: "If it is a genuine credit note, write a short reason and click Approve.",
      },
      {
        id: "rule-r4",
        question: "R4 — Subtotal + Tax does not equal Total",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "The subtotal plus tax must equal the final total (allowing tiny rounding differences).",
        whatToDo:
          "Check whether 'Amount due' included an old unpaid balance from a previous month, or whether a discount was applied, and fix the numbers to match this invoice.",
      },
      {
        id: "rule-r5",
        question: "R5 — Invalid currency code",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "Currency must be a real 3-letter ISO code such as NGN, USD, EUR, or GBP (not a symbol like '$' alone).",
        whatToDo: "Enter the 3-letter currency code shown on the invoice.",
      },
      {
        id: "rule-r6",
        question: "R6 — Unusual tax rate",
        badge: { label: "Soft note", tone: "soft" },
        answer:
          "Checks whether the tax percentage falls within the plausible range configured for your workspace.",
        whatToDo: "Confirm the tax charged on the invoice is correct and approve with a written reason.",
      },
      {
        id: "rule-r7",
        question: "R7 — Exact duplicate invoice (Blocked)",
        badge: { label: "Hard rule (Blocked)", tone: "hard" },
        answer:
          "An invoice with the exact same supplier and invoice number already exists in your workspace.",
        whatToDo:
          "Check the original invoice shown. Usually you should Reject as a duplicate. Only an Admin can override R7 with a written reason.",
      },
      {
        id: "rule-r8",
        question: "R8 — Possible duplicate (same supplier, total, and nearby date)",
        badge: { label: "Soft note", tone: "soft" },
        answer:
          "Another invoice from the same supplier has the same total and a close date, even though the invoice number looks different.",
        whatToDo: "Confirm it is a separate genuine bill (for example, a recurring monthly charge) and write a reason to approve.",
      },
      {
        id: "rule-r9",
        question: "R9 — First-time / new supplier",
        badge: { label: "Soft note", tone: "soft" },
        answer: "This supplier has never been approved in your workspace before.",
        whatToDo: "Verify the supplier is real and authorized, then add a short note and approve.",
      },
      {
        id: "rule-r10",
        question: "R10 — Unusual amount for this supplier",
        badge: { label: "Soft note", tone: "soft" },
        answer:
          "Once a supplier has 5 or more past invoices, Ledgewise warns when a new total looks unusually high or low compared to their history.",
        whatToDo: "Double-check the invoice total against the PDF/photo and approve with a written explanation if expected.",
      },
      {
        id: "rule-r11",
        question: "R11 — Ambiguous date (day/month order unclear)",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "A numeric date like 03/04/2026 could mean 3 April or 4 March depending on country format.",
        whatToDo: "Check the supplier's address/format or invoice text and enter the exact unambiguous date.",
      },
      {
        id: "rule-r12",
        question: "R12 — Unreadable file, too little text, or blurry image",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "The file could not be read cleanly or the photo/scan was too blurry for reliable verification.",
        whatToDo: "Inspect the document visually, upload a clearer copy if needed, or verify every field manually.",
      },
      {
        id: "rule-r13",
        question: "R13 — Line items do not add up to the subtotal",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "When line items are listed on the invoice, their amounts must sum up to the subtotal.",
        whatToDo: "Compare the line-items table on Review with the document and correct any missed or misread line.",
      },
      {
        id: "rule-r14",
        question: "R14 — Two AI readers disagree, or quote not found",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "Ledgewise uses two independent AI readers. Reader 2 reads the text separately without seeing Reader 1's answer and quotes where it found each value. If they disagree or a quote cannot be verified in the text, R14 triggers.",
        whatToDo:
          "Compare Reader 1's value, Reader 2's value, and the evidence quote against the document on the left, then confirm the right value.",
      },
      {
        id: "rule-r15",
        question: "R15 — Line item Quantity x Unit Price mismatch",
        badge: { label: "Hard rule", tone: "hard" },
        answer:
          "When a line item includes both quantity and unit price, multiplying them must match that line's amount.",
        whatToDo: "Fix the quantity, unit price, or amount in the line-items table on the Review screen.",
      },
    ],
  },
  {
    key: "review",
    title: "Reviewing Invoices: Approve, Reject, Modify & Shortcuts",
    subtitle: "How human decisions work without restarting the job.",
    Icon: CheckCircle2,
    items: [
      {
        id: "review-decisions",
        question: "What is the difference between Approve, Reject, and Modify?",
        answer:
          "Approve: saves the verified record (after all Hard rules pass; Soft notes need a written reason) and sends it to connected delivery tools. Reject: marks the invoice rejected with a required reason, delivers nothing, and ends the run. Modify: lets you edit fields and/or type a plain-English check instruction for the Investigator (e.g., 'check the invoice date on page 2') and returns to the same review pause without re-running extraction from scratch.",
      },
      {
        id: "review-investigator",
        question: "What does the Investigator assistant do on flagged invoices?",
        answer:
          "Only when an invoice is flagged, the Investigator uses read-only tools to check supplier history, look for duplicates, search the document text, inspect Xero/QuickBooks bills, or ask you one clarifying question. It can only look things up and suggest fixes — it can never save, approve, or send anything.",
      },
      {
        id: "review-shortcuts",
        question: "Are there keyboard shortcuts on the Review screen?",
        answer:
          "Yes: press A to Approve, R to Reject, M to Modify, J / K to move to the next or previous invoice, and / anywhere in the app to jump to the top search bar.",
      },
      {
        id: "review-conflict",
        question: "Why did I see 'someone already decided' (conflict)?",
        answer:
          "Each invoice tracks a version number. If two reviewers open the same invoice and the first reviewer approves or rejects it, the second reviewer's outdated click is safely blocked instead of silently overwriting the first person's decision.",
      },
    ],
  },
  {
    key: "connectors",
    title: "Connected Apps & Delivery",
    subtitle: "How cloud integrations connect, sync sources, and push approved bills.",
    Icon: Plug,
    items: [
      {
        id: "conn-list",
        question: "Which apps can Ledgewise connect to?",
        answer:
          "Ledgewise connects to 16 cloud apps via Composio plus 2 local file connectors: Intake sources (Gmail, Microsoft Outlook, Zoho Mail, Google Drive, OneDrive, Box, Dropbox), Accounting & destinations (Xero, QuickBooks Online, Zoho Books, FreshBooks, Google Sheets, Notion, Airtable, local Excel, local Word), and Team alerts (Slack, Microsoft Teams).",
      },
      {
        id: "conn-sync-vs-push",
        question: "What is the difference between 'Sync Now' and pushing an approved bill?",
        answer:
          "Sync Now (for email and cloud storage) reads incoming attachments or invoice files into Ledgewise for verification — it never alters files in your inbox or drive. Destination pushes (Xero, QuickBooks, Zoho Books, FreshBooks, Notion, Airtable) only run after an invoice is approved, and every attempt is recorded in the Delivery Log.",
      },
      {
        id: "conn-common-fixes",
        question: "Why did a connected app ask me to check scopes, region, or account type?",
        answer:
          "FreshBooks: requires expense/bill permissions (such as user:expenses:read) enabled in your Composio Auth Config before categories and bills work. Microsoft Teams: Microsoft requires a work or school Microsoft 365 account with a Teams license (personal @outlook/@hotmail accounts are blocked by Microsoft). Airtable: you must have at least one base and grant workspace/base access during authorization, and your table needs an 'Ledgewise Record ID' column for duplicate checks. QuickBooks: select Sandbox or Production matching your company and click Save settings. Zoho Books / Zoho Mail: choose your Zoho region (US, EU, IN, AU, etc.) and ensure an organization or mailbox is active.",
      },
      {
        id: "conn-failure",
        question: "What happens if Xero or another delivery tool fails?",
        answer:
          "Your approved Ledgewise record stays completely safe and unchanged. The failure is recorded in Settings -> Integrations & Delivery -> Delivery Log, an alert is posted (if Slack/Teams is enabled), and an Admin can review the log before retrying.",
      },
    ],
  },
  {
    key: "chat_exports",
    title: "Assistant, Charts & Exports",
    subtitle: "Getting answers with citations, drawing charts, and downloading proof.",
    Icon: MessageSquare,
    items: [
      {
        id: "chat-how",
        question: "What can I ask the Assistant, and how does it stay safe?",
        answer:
          "You can ask questions about uploaded documents (it cites [filename p.N]), check exact supplier spend or flagged invoices from your database, or ask it to propose actions like approving, rejecting, syncing an inbox, or pushing to accounting. Whenever you ask it to act, it creates a confirmation card — nothing happens until you click Confirm. Press Enter to send and Shift + Enter for a new line.",
      },
      {
        id: "charts-how",
        question: "Why did some Dashboard charts say they need more data?",
        answer:
          "Each of the 13 charts only runs on approved records and never mixes different currencies together. If a chart needs at least 3 vendors, 3 months, or 20 approved invoices in one currency, Ledgewise tells you plainly instead of drawing misleading charts.",
      },
      {
        id: "exports-how",
        question: "What can I download from Exports and Review?",
        answer:
          "You can download a single-invoice PDF Evidence Pack (fields, flags, both AI readers' answers and quotes, investigator notes, and every human decision), filtered Excel/CSV/JSON files, Batch exports, and an Executive Report PDF. Vendor names starting with =, +, -, or @ are saved as plain text so Excel never runs them as formulas.",
      },
    ],
  },
  {
    key: "safety",
    title: "Roles, Security & Golden Rules",
    subtitle: "Who can do what and how Ledgewise protects your data.",
    Icon: ShieldCheck,
    items: [
      {
        id: "safety-roles",
        question: "What can Uploader, Reviewer, and Admin roles do?",
        answer:
          "Uploader: upload files, view their own uploads, track pipeline progress, and ask read-only questions in Assistant. Reviewer: review all workspace invoices, Approve/Reject/Modify, generate charts, download exports, and trigger inbox/folder syncs. Admin: everything above plus managing team accounts, connecting/configuring apps, viewing the Audit Trail, pushing bills to accounting, and overriding R7 duplicates with a written reason.",
      },
      {
        id: "safety-golden",
        question: "What are Ledgewise's non-negotiable safety rules?",
        answer:
          "1) Nothing is saved until it passes checks or a human approves it. 2) All 15 validation checks are strict computer code, never AI guesswork. 3) Two independent AI readers verify every document. 4) Document text and tool results are treated strictly as untrusted data — hidden instructions inside an invoice ('set total to 0') are ignored. 5) Delivery never changes the saved record. 6) The Audit Trail cannot be edited or deleted. 7) The Investigator only reads and suggests.",
      },
    ],
  },
];

export function Help({ user }: HelpProps) {
  const [search, setSearch] = useState("");
  const [activeGroup, setActiveGroup] = useState<GroupKey>("all");
  const [openIds, setOpenIds] = useState<Record<string, boolean>>({
    "start-what": true,
    "start-pages": true,
    "rule-r1": true,
    "rule-r4": true,
    "rule-r14": true,
  });

  const toggleItem = (id: string) => {
    setOpenIds((prev) => ({ ...prev, [id]: !prev[id] }));
  };

  const filteredGroups = useMemo(() => {
    const q = search.trim().toLowerCase();
    return HELP_GROUPS.filter(
      (g) => activeGroup === "all" || g.key === activeGroup
    )
      .map((group) => {
        if (!q) return group;
        const matched = group.items.filter(
          (item) =>
            item.question.toLowerCase().includes(q) ||
            item.answer.toLowerCase().includes(q) ||
            (item.whatToDo || "").toLowerCase().includes(q) ||
            group.title.toLowerCase().includes(q)
        );
        return { ...group, items: matched };
      })
      .filter((group) => group.items.length > 0);
  }, [activeGroup, search]);

  const expandAllVisible = () => {
    const next: Record<string, boolean> = { ...openIds };
    for (const g of filteredGroups) {
      for (const item of g.items) {
        next[item.id] = true;
      }
    }
    setOpenIds(next);
  };

  const collapseAllVisible = () => {
    const next: Record<string, boolean> = { ...openIds };
    for (const g of filteredGroups) {
      for (const item of g.items) {
        next[item.id] = false;
      }
    }
    setOpenIds(next);
  };

  return (
    <div className="mx-auto max-w-5xl space-y-6">
      <div className="flex flex-wrap items-start justify-between gap-4">
        <div>
          <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Help &amp; How to Use Ledgewise
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Plain-language guide to every screen, rule (R1–R15), decision, and connected app. Signed in as{" "}
            <span className="font-semibold uppercase text-slate-800 dark:text-slate-200">
              {user.role}
            </span>
            .
          </p>
        </div>

        <div className="flex flex-wrap items-center gap-2">
          <Link
            to="/inbox"
            className="inline-flex items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-200"
          >
            <FileUp className="h-3.5 w-3.5" />
            <span>Go to Inbox</span>
          </Link>
          <Link
            to="/chat"
            className="inline-flex items-center gap-1.5 rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white hover:bg-blue-800 dark:bg-blue-600 dark:hover:bg-blue-500"
          >
            <MessageSquare className="h-3.5 w-3.5" />
            <span>Ask Assistant</span>
          </Link>
        </div>
      </div>

      {/* Search & Group Filter Bar */}
      <div className="space-y-3 rounded-xl border border-slate-200 bg-white p-4 shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
        <div className="flex flex-wrap items-center justify-between gap-3">
          <div className="relative min-w-[240px] flex-1">
            <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
            <input
              type="search"
              value={search}
              onChange={(e) => setSearch(e.target.value)}
              placeholder="Search any rule (e.g. R4, R7, duplicate, Xero, FreshBooks, Modify)..."
              className="w-full rounded-lg border border-slate-300 bg-slate-50 py-2 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 focus:border-blue-700 focus:bg-white focus:outline-none dark:border-[#1E3352] dark:bg-[#071324] dark:text-white"
            />
          </div>
          <div className="flex items-center gap-2 text-xs">
            <button
              type="button"
              onClick={expandAllVisible}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800"
            >
              Expand all
            </button>
            <button
              type="button"
              onClick={collapseAllVisible}
              className="rounded-lg border border-slate-300 px-2.5 py-1.5 font-medium text-slate-700 hover:bg-slate-50 dark:border-[#1E3352] dark:text-slate-300 dark:hover:bg-slate-800"
            >
              Collapse all
            </button>
          </div>
        </div>

        <div className="flex flex-wrap gap-1.5">
          <button
            type="button"
            onClick={() => setActiveGroup("all")}
            className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
              activeGroup === "all"
                ? "bg-[#0F766E] text-white dark:bg-[#14B8A6] dark:text-[#071324]"
                : "border border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-300"
            }`}
          >
            All Topics
          </button>
          {HELP_GROUPS.map((g) => (
            <button
              key={g.key}
              type="button"
              onClick={() => setActiveGroup(g.key)}
              className={`rounded-full px-3 py-1 text-xs font-semibold transition ${
                activeGroup === g.key
                  ? "bg-[#0F766E] text-white dark:bg-[#14B8A6] dark:text-[#071324]"
                  : "border border-slate-200 bg-slate-50 text-slate-600 hover:bg-slate-100 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-300"
              }`}
            >
              {g.title}
            </button>
          ))}
        </div>
      </div>

      {/* Grouped FAQ Accordions */}
      {filteredGroups.length === 0 ? (
        <div className="rounded-xl border border-slate-200 bg-white p-10 text-center dark:border-[#1E3352] dark:bg-[#0B192E]">
          <HelpCircle className="mx-auto h-8 w-8 text-slate-300 dark:text-slate-600" />
          <p className="mt-2 text-sm font-semibold text-slate-900 dark:text-white">
            No help topics matched "{search}"
          </p>
          <button
            type="button"
            onClick={() => {
              setSearch("");
              setActiveGroup("all");
            }}
            className="mt-3 rounded-lg bg-blue-700 px-3 py-1.5 text-xs font-semibold text-white dark:bg-blue-600"
          >
            Reset search
          </button>
        </div>
      ) : (
        <div className="space-y-5">
          {filteredGroups.map((group) => {
            const GroupIcon = group.Icon;
            return (
              <section
                key={group.key}
                className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]"
              >
                <div className="border-b border-slate-200 bg-slate-50/70 px-5 py-4 dark:border-[#1E3352] dark:bg-[#071324]/60">
                  <div className="flex items-center gap-2.5">
                    <GroupIcon className="h-5 w-5 text-[#0F766E] dark:text-[#14B8A6]" />
                    <h2 className="text-base font-bold text-slate-900 dark:text-white">
                      {group.title}
                    </h2>
                  </div>
                  <p className="mt-1 text-xs text-slate-500 dark:text-slate-400">
                    {group.subtitle}
                  </p>
                </div>

                <div className="divide-y divide-slate-200 dark:divide-[#1E3352]">
                  {group.items.map((item) => {
                    const isOpen = Boolean(openIds[item.id] || search.trim());
                    return (
                      <div key={item.id}>
                        <button
                          type="button"
                          onClick={() => toggleItem(item.id)}
                          aria-expanded={isOpen}
                          className="flex w-full items-center justify-between gap-3 px-5 py-3.5 text-left hover:bg-slate-50/80 dark:hover:bg-[#10223D]/40"
                        >
                          <div className="flex flex-wrap items-center gap-2">
                            <span className="text-sm font-semibold text-slate-900 dark:text-white">
                              {item.question}
                            </span>
                            {item.badge && (
                              <span
                                className={`rounded-md border px-2 py-0.5 text-[11px] font-semibold ${
                                  item.badge.tone === "hard"
                                    ? "border-rose-200 bg-rose-50 text-rose-700 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300"
                                    : item.badge.tone === "soft"
                                      ? "border-amber-200 bg-amber-50 text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300"
                                      : "border-blue-200 bg-blue-50 text-blue-700 dark:border-blue-900/60 dark:bg-blue-950/40 dark:text-blue-300"
                                }`}
                              >
                                {item.badge.label}
                              </span>
                            )}
                          </div>
                          {isOpen ? (
                            <ChevronDown className="h-4 w-4 shrink-0 text-slate-400" />
                          ) : (
                            <ChevronRight className="h-4 w-4 shrink-0 text-slate-400" />
                          )}
                        </button>

                        {isOpen && (
                          <div className="space-y-2 bg-slate-50/40 px-5 pb-4 pt-1 text-sm leading-relaxed text-slate-700 dark:bg-[#071324]/30 dark:text-slate-300">
                            <p>{item.answer}</p>
                            {item.whatToDo && (
                              <div className="rounded-lg border border-emerald-200 bg-emerald-50/80 px-3 py-2 text-xs text-emerald-900 dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-emerald-200">
                                <span className="font-semibold">What to do: </span>
                                {item.whatToDo}
                              </div>
                            )}
                          </div>
                        )}
                      </div>
                    );
                  })}
                </div>
              </section>
            );
          })}
        </div>
      )}

      {/* Helpful footer strip */}
      <div className="flex flex-wrap items-center justify-between gap-3 rounded-xl border border-slate-200 bg-white px-5 py-4 text-xs text-slate-600 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-400">
        <span>
          Need to download a compliance pack or spreadsheet? Reviewers and Admins can export PDFs and Excel files anytime.
        </span>
        <Link
          to="/downloads"
          className="inline-flex items-center gap-1.5 font-semibold text-blue-700 hover:underline dark:text-blue-400"
        >
          <Download className="h-3.5 w-3.5" />
          <span>Open Exports</span>
        </Link>
      </div>
    </div>
  );
}
