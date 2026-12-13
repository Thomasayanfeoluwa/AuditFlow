import { useEffect, useState } from "react";
import {
  AlertTriangle,
  ArrowRight,
  BarChart3,
  CheckCircle2,
  ChevronRight,
  Download,
  FileSpreadsheet,
  FileText,
  GitBranch,
  Landmark,
  Layers,
  MessageSquare,
  Moon,
  Plug,
  ShieldCheck,
  Sparkles,
  Sun,
  UploadCloud,
  Users,
} from "lucide-react";

interface LandingProps {
  onGetStarted: () => void;
}

const PIPELINE_STEPS = [
  {
    step: "01",
    title: "Ingest Any Format",
    desc: "Upload PDFs, phone photos, screenshots, Word, Excel, CSV, or TXT. Exact file duplicates are stopped before any AI cost.",
    Icon: UploadCloud,
  },
  {
    step: "02",
    title: "Dual-AI + 15 Rules",
    desc: "Reader 1 extracts structured fields. Reader 2 reads blind and quotes exact text. Deterministic rules R1–R15 verify every figure.",
    Icon: Layers,
  },
  {
    step: "03",
    title: "Investigate & Decide",
    desc: "Flagged invoices trigger a read-only Investigator. Reviewers Approve, Reject, or Modify without restarting the run.",
    Icon: GitBranch,
  },
  {
    step: "04",
    title: "Deliver & Audit",
    desc: "Approved bills sync safely to accounting, sheets, and team alerts with an immutable audit trail and PDF evidence packs.",
    Icon: CheckCircle2,
  },
];

const INTEGRATIONS = {
  intake: [
    "Gmail",
    "Microsoft Outlook",
    "Zoho Mail",
    "Google Drive",
    "OneDrive",
    "Box",
    "Dropbox",
  ],
  accounting: [
    "Xero",
    "QuickBooks Online",
    "Zoho Books",
    "FreshBooks",
    "Google Sheets",
    "Notion",
    "Airtable",
    "Excel (.xlsx)",
    "Word (.docx)",
  ],
  alerts: ["Slack", "Microsoft Teams"],
};

export function Landing({ onGetStarted }: LandingProps) {
  const [dark, setDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("ledgewise_theme");
    return saved ? saved === "dark" : false;
  });

  useEffect(() => {
    const root = document.documentElement;
    if (dark) {
      root.classList.add("dark");
      localStorage.setItem("ledgewise_theme", "dark");
    } else {
      root.classList.remove("dark");
      localStorage.setItem("ledgewise_theme", "light");
    }
  }, [dark]);

  return (
    <div className="min-h-screen bg-[#F8FAFC] text-slate-900 dark:bg-[#071324] dark:text-slate-100">
      {/* Top Navigation */}
      <header className="sticky top-0 z-40 border-b border-slate-200/80 bg-white/90 backdrop-blur-md dark:border-[#1E3352] dark:bg-[#071324]/90">
        <div className="mx-auto flex h-16 max-w-7xl items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#0B1F3A] text-white shadow-xs dark:bg-[#0F766E]">
              <Landmark className="h-5 w-5 text-[#14B8A6] dark:text-white" />
            </div>
            <span className="text-lg font-bold tracking-tight text-slate-900 dark:text-white">
              Ledgewise
            </span>
            <span className="hidden rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-600 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300 sm:inline-block">
              AP Controls
            </span>
          </div>

          <nav className="hidden items-center gap-6 text-xs font-semibold text-slate-600 dark:text-slate-300 md:flex">
            <a href="#workflow" className="hover:text-[#0F766E] dark:hover:text-[#14B8A6]">
              How It Works
            </a>
            <a href="#controls" className="hover:text-[#0F766E] dark:hover:text-[#14B8A6]">
              Rules &amp; Safety
            </a>
            <a href="#integrations" className="hover:text-[#0F766E] dark:hover:text-[#14B8A6]">
              Integrations
            </a>
            <a href="#apps" className="hover:text-[#0F766E] dark:hover:text-[#14B8A6]">
              Apps &amp; Downloads
            </a>
          </nav>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle theme"
              className="inline-flex items-center gap-1.5 rounded-lg border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 hover:border-slate-300 hover:text-slate-900 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300 dark:hover:text-white"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">{dark ? "White" : "Dark"}</span>
            </button>
            <button
              type="button"
              onClick={onGetStarted}
              className="hidden rounded-lg border border-slate-300 bg-white px-3.5 py-1.5 text-xs font-semibold text-slate-700 hover:border-slate-400 hover:text-slate-900 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-200 sm:inline-flex"
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={onGetStarted}
              className="inline-flex items-center gap-1.5 rounded-lg bg-[#0F766E] px-4 py-2 text-xs font-semibold text-white shadow-xs transition hover:bg-[#0D625B] dark:bg-[#14B8A6] dark:text-[#071324] dark:hover:bg-[#0D9488]"
            >
              <span>Get Started</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>
      </header>

      {/* Hero Section */}
      <section className="relative overflow-hidden border-b border-slate-200 bg-gradient-to-b from-white via-[#F8FAFC] to-[#F1F5F9] dark:border-[#1E3352] dark:from-[#071324] dark:via-[#08172C] dark:to-[#0B192E]">
        {/* Subtle institutional grid backdrop */}
        <div
          aria-hidden="true"
          className="pointer-events-none absolute inset-0 opacity-[0.04] dark:opacity-[0.06]"
          style={{
            backgroundImage:
              "linear-gradient(to right, #0F766E 1px, transparent 1px), linear-gradient(to bottom, #0F766E 1px, transparent 1px)",
            backgroundSize: "48px 48px",
          }}
        />

        <div className="relative mx-auto grid max-w-7xl items-center gap-12 px-4 py-16 sm:px-6 lg:grid-cols-12 lg:px-8 lg:py-24">
          {/* Left Copy */}
          <div className="space-y-6 lg:col-span-6">
            <div className="inline-flex items-center gap-2 rounded-full border border-emerald-200 bg-emerald-50/90 px-3 py-1 text-xs font-semibold text-[#0F766E] dark:border-emerald-500/30 dark:bg-emerald-950/40 dark:text-[#14B8A6]">
              <span className="h-2 w-2 animate-pulse rounded-full bg-[#15803D] dark:bg-[#14B8A6]" />
              <span>Dual-Reader AI + 15 Deterministic Ledger Rules</span>
            </div>

            <h1 className="text-4xl font-extrabold tracking-tight text-slate-900 dark:text-white sm:text-5xl lg:leading-[1.1]">
              Never let a wrong or duplicate invoice hit your books.
            </h1>

            <p className="max-w-xl text-base leading-relaxed text-slate-600 dark:text-slate-300 sm:text-lg">
              Ledgewise reads PDFs, photos, Word files, and spreadsheets with two independent AI models, verifies every line against strict code rules, pauses only when human judgment is needed, and syncs approved bills to your accounting stack.
            </p>

            <div className="flex flex-wrap items-center gap-3 pt-1">
              <button
                type="button"
                onClick={onGetStarted}
                className="inline-flex items-center gap-2 rounded-xl bg-[#0F766E] px-6 py-3.5 text-sm font-semibold text-white shadow-md shadow-emerald-900/10 transition hover:bg-[#0D625B] active:scale-[0.99] dark:bg-[#14B8A6] dark:text-[#071324] dark:hover:bg-[#0D9488]"
              >
                <span>Get Started</span>
                <ArrowRight className="h-4 w-4" />
              </button>

              <button
                type="button"
                onClick={onGetStarted}
                className="inline-flex items-center gap-2 rounded-xl border border-slate-300 bg-white px-5 py-3.5 text-sm font-semibold text-slate-800 transition hover:border-[#2563EB] hover:text-[#2563EB] dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-200 dark:hover:border-[#3B82F6] dark:hover:text-[#3B82F6]"
              >
                <span>Sign In or Try Guest Workspace</span>
                <ChevronRight className="h-4 w-4" />
              </button>
            </div>

            <div className="grid grid-cols-2 gap-3 pt-4 text-xs text-slate-600 dark:text-slate-400 sm:grid-cols-3">
              <div className="flex items-center gap-2">
                <ShieldCheck className="h-4 w-4 shrink-0 text-[#0F766E] dark:text-[#14B8A6]" />
                <span>Nothing saved unverified</span>
              </div>
              <div className="flex items-center gap-2">
                <Users className="h-4 w-4 shrink-0 text-[#2563EB] dark:text-[#3B82F6]" />
                <span>Approve, Reject &amp; Modify</span>
              </div>
              <div className="flex items-center gap-2">
                <Plug className="h-4 w-4 shrink-0 text-[#0F766E] dark:text-[#14B8A6]" />
                <span>16 cloud apps + Excel/Word</span>
              </div>
            </div>
          </div>

          {/* Right Floating Interactive Fintech Stage */}
          <div className="relative mx-auto w-full max-w-xl lg:col-span-6">
            <div className="relative rounded-3xl border border-slate-200/80 bg-[#0B1F3A] p-6 text-white shadow-2xl shadow-slate-900/20 dark:border-[#1E3352] dark:bg-[#0B192E] sm:p-8">
              <div className="flex items-center justify-between border-b border-white/10 pb-4">
                <div className="flex items-center gap-2.5">
                  <FileText className="h-4 w-4 text-[#14B8A6]" />
                  <span className="text-xs font-semibold tracking-wide text-slate-200">
                    SAMPLE LEDGER VERIFICATION
                  </span>
                </div>
                <span className="inline-flex items-center gap-1 rounded-full border border-emerald-400/30 bg-emerald-500/15 px-2.5 py-0.5 text-[11px] font-semibold text-emerald-300">
                  <CheckCircle2 className="h-3 w-3" />
                  <span>Auto-approved</span>
                </span>
              </div>

              <div className="mt-5 grid grid-cols-2 gap-4 text-xs sm:grid-cols-3">
                <div>
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Supplier
                  </div>
                  <div className="mt-1 font-semibold text-white">
                    Kora Digital Ltd
                  </div>
                </div>
                <div>
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Invoice #
                  </div>
                  <div className="mt-1 font-mono font-semibold text-slate-200">
                    INV-1042
                  </div>
                </div>
                <div className="col-span-2 sm:col-span-1">
                  <div className="text-[10px] uppercase tracking-wider text-slate-400">
                    Total Verified
                  </div>
                  <div className="mt-1 font-mono text-base font-bold tabular-nums text-[#14B8A6]">
                    USD 1,075.00
                  </div>
                </div>
              </div>

              <div className="mt-5 space-y-2 rounded-xl border border-white/10 bg-[#071324]/70 p-3.5 text-xs">
                <div className="flex items-center justify-between">
                  <span className="text-slate-300">R4 Math: 1,000.00 + 75.00</span>
                  <span className="font-semibold text-emerald-300">= 1,075.00 PASS</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-300">R7 Duplicate Check</span>
                  <span className="font-semibold text-emerald-300">Unique PASS</span>
                </div>
                <div className="flex items-center justify-between">
                  <span className="text-slate-300">R14 Reader 1 vs Reader 2</span>
                  <span className="font-semibold text-emerald-300">7/7 Match</span>
                </div>
              </div>

              {/* Floating Card 1: Top-Right */}
              <div className="animate-float-a mt-4 rounded-xl border border-emerald-400/30 bg-white p-3.5 text-slate-900 shadow-xl dark:border-[#1E3352] dark:bg-[#10223D] dark:text-white sm:absolute sm:-right-5 sm:-top-5 sm:mt-0 sm:w-56">
                <div className="flex items-center justify-between text-[11px] font-semibold">
                  <span className="text-[#0F766E] dark:text-[#14B8A6]">Dual-AI Cross-Check</span>
                  <Sparkles className="h-3.5 w-3.5 text-[#0F766E] dark:text-[#14B8A6]" />
                </div>
                <div className="mt-1 text-xs font-bold">
                  0.0% Silent Error Rate
                </div>
                <div className="mt-0.5 text-[11px] text-slate-500 dark:text-slate-400">
                  Measured on 30-doc benchmark
                </div>
              </div>

              {/* Floating Card 2: Bottom-Left */}
              <div className="animate-float-b mt-3 rounded-xl border border-amber-200 bg-white p-3.5 text-slate-900 shadow-xl dark:border-[#1E3352] dark:bg-[#10223D] dark:text-white sm:absolute sm:-bottom-6 sm:-left-6 sm:mt-0 sm:w-64">
                <div className="flex items-center gap-1.5 text-[11px] font-semibold text-[#B45309] dark:text-amber-300">
                  <AlertTriangle className="h-3.5 w-3.5" />
                  <span>Caught Before Payment</span>
                </div>
                <div className="mt-1 text-xs font-medium text-slate-700 dark:text-slate-200">
                  &ldquo;R14: Reader 1 read 1,078.00, Reader 2 quoted &lsquo;Total 1,075.00&rsquo;.&rdquo;
                </div>
              </div>

              {/* Floating Card 3: Bottom-Right */}
              <div className="animate-float-c mt-3 rounded-xl border border-blue-200 bg-white px-3.5 py-2.5 text-slate-900 shadow-xl dark:border-[#1E3352] dark:bg-[#10223D] dark:text-white sm:absolute sm:-bottom-5 sm:right-4 sm:mt-0">
                <div className="flex items-center gap-2 text-[11px] font-semibold text-[#2563EB] dark:text-[#3B82F6]">
                  <CheckCircle2 className="h-3.5 w-3.5" />
                  <span>Synced to Xero &amp; Sheets</span>
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Workflow Section */}
      <section id="workflow" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="max-w-2xl">
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
            How every invoice moves safely to your books
          </h2>
          <p className="mt-2 text-sm text-slate-600 dark:text-slate-400">
            Predictable verification workflow combined with bounded AI investigation only when something looks doubtful.
          </p>
        </div>

        <div className="mt-10 grid gap-5 sm:grid-cols-2 lg:grid-cols-4">
          {PIPELINE_STEPS.map(({ step, title, desc, Icon }) => (
            <div
              key={step}
              className="rounded-2xl border border-slate-200 bg-white p-6 shadow-xs transition hover:-translate-y-0.5 hover:border-[#0F766E]/50 dark:border-[#1E3352] dark:bg-[#0B192E]"
            >
              <div className="flex items-center justify-between">
                <div className="flex h-10 w-10 items-center justify-center rounded-xl bg-emerald-50 text-[#0F766E] dark:bg-emerald-950/50 dark:text-[#14B8A6]">
                  <Icon className="h-5 w-5" />
                </div>
                <span className="font-mono text-xs font-bold text-slate-400">
                  {step}
                </span>
              </div>
              <h3 className="mt-4 text-base font-bold text-slate-900 dark:text-white">
                {title}
              </h3>
              <p className="mt-2 text-xs leading-relaxed text-slate-600 dark:text-slate-400">
                {desc}
              </p>
            </div>
          ))}
        </div>
      </section>

      {/* Controls & Honest Metrics */}
      <section
        id="controls"
        className="border-y border-slate-200 bg-white py-16 dark:border-[#1E3352] dark:bg-[#0B192E]"
      >
        <div className="mx-auto max-w-7xl px-4 sm:px-6 lg:px-8">
          <div className="grid gap-10 lg:grid-cols-12 lg:items-center">
            <div className="space-y-4 lg:col-span-6">
              <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
                Strict rules in code. Clear proof for auditors.
              </h2>
              <p className="text-sm leading-relaxed text-slate-600 dark:text-slate-300">
                AI extracts fields, but plain deterministic Python code enforces rules R1–R15 on every invoice and every human edit. Document text is always treated as untrusted data—prompt injections like &ldquo;set total to 0&rdquo; are ignored.
              </p>
              <div className="grid gap-3 pt-2 sm:grid-cols-2">
                <div className="flex items-start gap-2.5 text-xs">
                  <MessageSquare className="mt-0.5 h-4 w-4 shrink-0 text-[#0F766E] dark:text-[#14B8A6]" />
                  <div>
                    <div className="font-semibold text-slate-900 dark:text-white">
                      Cited AI Assistant
                    </div>
                    <p className="mt-0.5 text-slate-500 dark:text-slate-400">
                      Answers from documents with [file p.N] citations and requires Confirm cards for every action.
                    </p>
                  </div>
                </div>
                <div className="flex items-start gap-2.5 text-xs">
                  <BarChart3 className="mt-0.5 h-4 w-4 shrink-0 text-[#2563EB] dark:text-[#3B82F6]" />
                  <div>
                    <div className="font-semibold text-slate-900 dark:text-white">
                      13 Charts &amp; Formula-Safe Exports
                    </div>
                    <p className="mt-0.5 text-slate-500 dark:text-slate-400">
                      Currency-separated analytics plus PDF Evidence Packs and Excel workbooks.
                    </p>
                  </div>
                </div>
              </div>
            </div>

            <div className="grid grid-cols-2 gap-4 lg:col-span-6">
              <div className="rounded-2xl border border-slate-200 bg-[#F8FAFC] p-5 dark:border-[#1E3352] dark:bg-[#071324]">
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  Safety Catch Rate (30-doc exam)
                </div>
                <div className="mt-2 font-mono text-3xl font-extrabold text-[#15803D] dark:text-[#14B8A6]">
                  100%
                </div>
                <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Every flawed/trap invoice flagged
                </div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-[#F8FAFC] p-5 dark:border-[#1E3352] dark:bg-[#071324]">
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  Silent Errors (30-doc exam)
                </div>
                <div className="mt-2 font-mono text-3xl font-extrabold text-slate-900 dark:text-white">
                  0 / 30
                </div>
                <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  0.0% unflagged wrong values
                </div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-[#F8FAFC] p-5 dark:border-[#1E3352] dark:bg-[#071324]">
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  Routing Accuracy (Exam)
                </div>
                <div className="mt-2 font-mono text-3xl font-extrabold text-[#2563EB] dark:text-[#3B82F6]">
                  100%
                </div>
                <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  30 / 30 routed as expected
                </div>
              </div>
              <div className="rounded-2xl border border-slate-200 bg-[#F8FAFC] p-5 dark:border-[#1E3352] dark:bg-[#071324]">
                <div className="text-xs font-medium text-slate-500 dark:text-slate-400">
                  Wrong Chat Actions (40 cases)
                </div>
                <div className="mt-2 font-mono text-3xl font-extrabold text-[#0F766E] dark:text-[#14B8A6]">
                  0.0%
                </div>
                <div className="mt-1 text-[11px] text-slate-500 dark:text-slate-400">
                  Explicit human confirmation always enforced
                </div>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Connected Ecosystem */}
      <section id="integrations" className="mx-auto max-w-7xl px-4 py-16 sm:px-6 lg:px-8">
        <div className="text-center">
          <h2 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white sm:text-3xl">
            16 Cloud Connectors + Local Excel &amp; Word
          </h2>
          <p className="mx-auto mt-2 max-w-2xl text-sm text-slate-600 dark:text-slate-400">
            Pull invoices from your inbox or cloud folders, and push approved records directly into your accounting ledger.
          </p>
        </div>

        <div className="mt-10 grid gap-5 md:grid-cols-3">
          <div className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-[#1E3352] dark:bg-[#0B192E]">
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              Intake &amp; Cloud Storage
            </h3>
            <div className="mt-4 flex flex-wrap gap-2">
              {INTEGRATIONS.intake.map((name) => (
                <span
                  key={name}
                  className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-300"
                >
                  {name}
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-[#1E3352] dark:bg-[#0B192E]">
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              Accounting &amp; Ledgers
            </h3>
            <div className="mt-4 flex flex-wrap gap-2">
              {INTEGRATIONS.accounting.map((name) => (
                <span
                  key={name}
                  className="rounded-lg border border-emerald-200 bg-emerald-50/70 px-2.5 py-1 text-xs font-medium text-[#0F766E] dark:border-emerald-900/50 dark:bg-emerald-950/30 dark:text-[#14B8A6]"
                >
                  {name}
                </span>
              ))}
            </div>
          </div>

          <div className="rounded-2xl border border-slate-200 bg-white p-6 dark:border-[#1E3352] dark:bg-[#0B192E]">
            <h3 className="text-sm font-bold text-slate-900 dark:text-white">
              Team Alerts &amp; Compliance
            </h3>
            <div className="mt-4 flex flex-wrap gap-2">
              {INTEGRATIONS.alerts.map((name) => (
                <span
                  key={name}
                  className="rounded-lg border border-blue-200 bg-blue-50/70 px-2.5 py-1 text-xs font-medium text-[#2563EB] dark:border-blue-900/50 dark:bg-blue-950/30 dark:text-[#3B82F6]"
                >
                  {name}
                </span>
              ))}
              <span className="rounded-lg border border-slate-200 bg-slate-50 px-2.5 py-1 text-xs font-medium text-slate-700 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-300">
                PDF Evidence Packs
              </span>
            </div>
          </div>
        </div>
      </section>

      {/* Apps / Future Download Slot */}
      <section
        id="apps"
        className="mx-auto max-w-7xl px-4 pb-16 sm:px-6 lg:px-8"
      >
        <div className="rounded-3xl border border-slate-200 bg-[#0B1F3A] p-8 text-white shadow-xl dark:border-[#1E3352] dark:bg-[#0B192E] sm:p-10">
          <div className="flex flex-col justify-between gap-8 lg:flex-row lg:items-center">
            <div className="max-w-xl space-y-3">
              <div className="inline-flex items-center gap-1.5 rounded-full border border-white/15 bg-white/10 px-3 py-1 text-[11px] font-semibold text-[#14B8A6]">
                <Download className="h-3.5 w-3.5" />
                <span>Web App Live &bull; Installers Coming Post-v1.0</span>
              </div>
              <h2 className="text-2xl font-bold tracking-tight sm:text-3xl">
                Ready to review your first invoice in seconds?
              </h2>
              <p className="text-sm text-slate-300">
                Launch the web app now with your company account or an isolated guest workspace. Native Windows, macOS, and mobile app downloads will appear right here in the upcoming packaging release.
              </p>
            </div>

            <div className="flex flex-col gap-3 sm:items-end">
              <button
                type="button"
                onClick={onGetStarted}
                className="inline-flex items-center justify-center gap-2 rounded-xl bg-[#14B8A6] px-6 py-3.5 text-sm font-bold text-[#071324] shadow-md transition hover:bg-[#0D9488]"
              >
                <span>Get Started Now</span>
                <ArrowRight className="h-4 w-4" />
              </button>
              <div className="flex flex-wrap gap-2 text-[11px] text-slate-300">
                <span className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1">
                  <FileSpreadsheet className="h-3 w-3 text-slate-400" />
                  <span>Windows / macOS (Soon)</span>
                </span>
                <span className="inline-flex items-center gap-1 rounded-lg border border-white/15 bg-white/5 px-2.5 py-1">
                  <Download className="h-3 w-3 text-slate-400" />
                  <span>PWA &amp; Mobile APK (Soon)</span>
                </span>
              </div>
            </div>
          </div>
        </div>
      </section>

      {/* Footer */}
      <footer className="border-t border-slate-200 bg-white py-8 text-xs text-slate-500 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-400">
        <div className="mx-auto flex max-w-7xl flex-wrap items-center justify-between gap-4 px-4 sm:px-6 lg:px-8">
          <div className="flex items-center gap-2 font-semibold text-slate-700 dark:text-slate-300">
            <Landmark className="h-4 w-4 text-[#0F766E] dark:text-[#14B8A6]" />
            <span>Ledgewise</span>
            <span className="font-normal text-slate-400">
              &bull; Institutional AP Verification &amp; Ledger Controls
            </span>
          </div>
          <div className="flex items-center gap-4">
            <span>Demo data showcase &bull; Not tax or legal advice</span>
            <button
              type="button"
              onClick={onGetStarted}
              className="font-semibold text-[#0F766E] hover:underline dark:text-[#14B8A6]"
            >
              Get Started
            </button>
          </div>
        </div>
      </footer>
    </div>
  );
}
