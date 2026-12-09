import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Eye,
  EyeOff,
  Landmark,
  Loader2,
  LogIn,
  Moon,
  ShieldCheck,
  Sun,
} from "lucide-react";

import { signIn, signUp, startSandbox, User } from "../api/client";

interface SignInProps {
  onSignedIn: (user: User) => void;
}

type AuthTab = "signin" | "signup";

const AUDITFLOW_CAPABILITIES = [
  "Dual-reader AI invoice extraction with line-item precision",
  "Automatic math, tax & duplicate bill verification",
  "Human-in-the-loop review queue with full audit trails",
  "1-click sync to Xero, QuickBooks, Slack & Google Sheets",
  "AI ledger assistant for instant spend & vendor insights",
];

function useTypewriter(phrases: string[]) {
  const [phraseIndex, setPhraseIndex] = useState(0);
  const [charCount, setCharCount] = useState(0);
  const [isDeleting, setIsDeleting] = useState(false);

  useEffect(() => {
    const current = phrases[phraseIndex] ?? "";

    if (!isDeleting && charCount === current.length) {
      const pause = setTimeout(() => setIsDeleting(true), 1800);
      return () => clearTimeout(pause);
    }

    if (isDeleting && charCount === 0) {
      const next = setTimeout(() => {
        setIsDeleting(false);
        setPhraseIndex((i) => (i + 1) % phrases.length);
      }, 280);
      return () => clearTimeout(next);
    }

    const speed = isDeleting ? 24 : 42;
    const timer = setTimeout(() => {
      setCharCount((c) => c + (isDeleting ? -1 : 1));
    }, speed);
    return () => clearTimeout(timer);
  }, [phrases, phraseIndex, charCount, isDeleting]);

  return (phrases[phraseIndex] ?? "").slice(0, charCount);
}

export function SignIn({ onSignedIn }: SignInProps) {
  const [tab, setTab] = useState<AuthTab>("signin");
  const typedCapability = useTypewriter(AUDITFLOW_CAPABILITIES);
  const [companyName, setCompanyName] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dark, setDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("auditflow_theme");
    return saved ? saved === "dark" : false;
  });

  useEffect(() => {
    const root = document.documentElement;
    if (dark) {
      root.classList.add("dark");
      localStorage.setItem("auditflow_theme", "dark");
    } else {
      root.classList.remove("dark");
      localStorage.setItem("auditflow_theme", "light");
    }
  }, [dark]);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const user =
        tab === "signin"
          ? await signIn(email.trim(), password)
          : await signUp({
              company_name: companyName.trim(),
              name: name.trim(),
              email: email.trim(),
              password,
            });
      onSignedIn(user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Authentication failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleInstantWorkspace = async () => {
    setError(null);
    setLoading(true);
    try {
      const user = await startSandbox();
      onSignedIn(user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not open workspace."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative flex min-h-screen flex-col justify-center bg-white px-4 py-12 dark:bg-[#0B0D11]">
      {/* Subtle architectural background glow */}
      <div className="pointer-events-none fixed inset-0 overflow-hidden">
        <div className="absolute -top-40 left-1/2 h-96 w-[44rem] -translate-x-1/2 rounded-full bg-blue-50/90 blur-3xl dark:bg-blue-600/10" />
      </div>

      {/* Theme Toggle */}
      <button
        type="button"
        onClick={() => setDark((d) => !d)}
        aria-label="Toggle theme"
        className="absolute right-6 top-6 z-10 inline-flex items-center gap-2 rounded-lg border border-slate-200 bg-white px-3 py-1.5 text-xs font-semibold text-slate-700 shadow-xs transition hover:border-blue-300 hover:bg-blue-50/50 dark:border-[#222733] dark:bg-[#12151C] dark:text-slate-200 dark:hover:border-blue-500/40 dark:hover:bg-[#171B24]"
      >
        {dark ? (
          <Sun className="h-3.5 w-3.5 text-amber-400" />
        ) : (
          <Moon className="h-3.5 w-3.5 text-blue-600" />
        )}
        <span>{dark ? "White" : "Dark"}</span>
      </button>

      <div className="relative z-10 mx-auto w-full max-w-[440px] space-y-6">
        {/* Brand Header */}
        <div className="text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-2xl bg-blue-600 text-white shadow-md shadow-blue-600/20 dark:bg-blue-600 dark:shadow-blue-600/25">
            <Landmark className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            AuditFlow
          </h1>
          <div className="mx-auto mt-2 flex min-h-[2.75rem] max-w-sm items-center justify-center">
            <p className="text-sm font-medium text-blue-600 dark:text-blue-400">
              <span>{typedCapability}</span>
              <span
                aria-hidden="true"
                className="ml-0.5 inline-block h-4 w-0.5 animate-pulse bg-blue-600 align-middle dark:bg-blue-400"
              />
            </p>
          </div>
        </div>

        {/* Auth Card */}
        <div className="overflow-hidden rounded-2xl border border-slate-200/90 bg-white shadow-xl shadow-slate-200/50 dark:border-[#222733] dark:bg-[#12151C] dark:shadow-black/40">
          {/* Mode Tabs */}
          <div className="grid grid-cols-2 border-b border-slate-200 bg-slate-50/70 p-1.5 dark:border-[#222733] dark:bg-[#0E1117]">
            <button
              type="button"
              onClick={() => {
                setTab("signin");
                setError(null);
              }}
              className={`rounded-xl py-2.5 text-sm font-semibold transition-all ${
                tab === "signin"
                  ? "bg-white text-blue-600 shadow-xs ring-1 ring-slate-200/80 dark:bg-[#171B24] dark:text-blue-400 dark:ring-[#2A3140]"
                  : "text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              Sign in
            </button>
            <button
              type="button"
              onClick={() => {
                setTab("signup");
                setError(null);
              }}
              className={`rounded-xl py-2.5 text-sm font-semibold transition-all ${
                tab === "signup"
                  ? "bg-white text-blue-600 shadow-xs ring-1 ring-slate-200/80 dark:bg-[#171B24] dark:text-blue-400 dark:ring-[#2A3140]"
                  : "text-slate-500 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
              }`}
            >
              Create account
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4 p-6 sm:p-7">
            {error && (
              <div className="flex items-start gap-2 rounded-xl border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {tab === "signup" && (
              <>
                <div>
                  <label
                    htmlFor="signup-company"
                    className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400"
                  >
                    Company Name
                  </label>
                  <div className="relative mt-1.5">
                    <Building2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
                    <input
                      id="signup-company"
                      type="text"
                      required
                      minLength={2}
                      value={companyName}
                      onChange={(e) => setCompanyName(e.target.value)}
                      placeholder="Acme Logistics Ltd"
                      className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-9 pr-3 text-sm text-slate-900 transition focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="signup-name"
                    className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400"
                  >
                    Full Name
                  </label>
                  <input
                    id="signup-name"
                    type="text"
                    required
                    minLength={2}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Alex Taylor"
                    className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 transition focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
                  />
                </div>
              </>
            )}

            <div>
              <label
                htmlFor="auth-email"
                className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400"
              >
                Work Email
              </label>
              <input
                id="auth-email"
                type="email"
                required
                value={email}
                onChange={(e) => setEmail(e.target.value)}
                placeholder="you@company.com"
                className="mt-1.5 w-full rounded-xl border border-slate-200 bg-white px-3.5 py-2.5 text-sm text-slate-900 transition focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
              />
            </div>

            <div>
              <label
                htmlFor="auth-password"
                className="block text-xs font-semibold uppercase tracking-wide text-slate-600 dark:text-slate-400"
              >
                Password
              </label>
              <div className="relative mt-1.5">
                <input
                  id="auth-password"
                  type={showPassword ? "text" : "password"}
                  required
                  minLength={tab === "signup" ? 8 : 1}
                  value={password}
                  onChange={(e) => setPassword(e.target.value)}
                  placeholder={
                    tab === "signup" ? "Minimum 8 characters" : "••••••••"
                  }
                  className="w-full rounded-xl border border-slate-200 bg-white py-2.5 pl-3.5 pr-10 text-sm text-slate-900 transition focus:border-blue-600 focus:outline-none focus:ring-2 focus:ring-blue-600/15 dark:border-[#262C3A] dark:bg-[#0E1117] dark:text-white dark:focus:border-blue-500"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded-lg p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                >
                  {showPassword ? (
                    <EyeOff className="h-4 w-4" />
                  ) : (
                    <Eye className="h-4 w-4" />
                  )}
                </button>
              </div>
            </div>

            <button
              type="submit"
              disabled={loading}
              className="flex w-full items-center justify-center gap-2 rounded-xl bg-blue-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm shadow-blue-600/20 transition hover:bg-blue-700 disabled:opacity-50 dark:bg-blue-600 dark:hover:bg-blue-500"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <LogIn className="h-4 w-4" />
              )}
              <span>
                {loading
                  ? "Signing in..."
                  : tab === "signin"
                    ? "Sign in to AuditFlow"
                    : "Create Company Workspace"}
              </span>
            </button>

            {tab === "signup" && (
              <p className="text-center text-[11px] text-slate-500 dark:text-slate-400">
                Invite team members and manage Reviewer &amp; Uploader permissions in Settings.
              </p>
            )}
          </form>
        </div>

        {/* Quick Guest Workspace */}
        <div className="rounded-2xl border border-slate-200/90 bg-slate-50/60 p-4 shadow-xs dark:border-[#222733] dark:bg-[#12151C]">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-slate-900 dark:text-white">
                <CheckCircle2 className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
                <span>Quick Workspace Access</span>
              </div>
              <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                Open a private temporary workspace without creating an account.
              </p>
            </div>
            <button
              type="button"
              disabled={loading}
              onClick={handleInstantWorkspace}
              className="inline-flex shrink-0 items-center gap-1.5 rounded-xl border border-blue-200 bg-blue-50 px-3.5 py-2 text-xs font-semibold text-blue-700 transition hover:bg-blue-100 disabled:opacity-50 dark:border-blue-500/30 dark:bg-blue-500/10 dark:text-blue-400 dark:hover:bg-blue-500/20"
            >
              <span>Open Workspace</span>
              <ArrowRight className="h-3.5 w-3.5" />
            </button>
          </div>
        </div>

        <div className="flex items-center justify-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <ShieldCheck className="h-3.5 w-3.5 text-blue-600 dark:text-blue-400" />
          <span>Role-based access • Private company ledgers • Complete audit trail</span>
        </div>
      </div>
    </div>
  );
}
