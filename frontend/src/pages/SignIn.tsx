import { useEffect, useState } from "react";
import {
  AlertCircle,
  ArrowRight,
  Building2,
  CheckCircle2,
  Eye,
  EyeOff,
  KeyRound,
  Landmark,
  Loader2,
  LogIn,
  Moon,
  ShieldCheck,
  Sun,
} from "lucide-react";

import { signIn, signUp, startSandbox, User } from "../api/client";
import { AuditShowcasePanel } from "../components/auth/AuditShowcasePanel";

interface SignInProps {
  onSignedIn: (user: User) => void;
  onBackToLanding?: () => void;
}

type AuthTab = "signin" | "signup";

const LEDGEWISE_CAPABILITIES = [
  "Dual-reader AI invoice extraction with line-item precision",
  "Automatic math, tax & duplicate bill verification",
  "Human-in-the-loop review queue with full audit trails",
  "Direct sync to Xero, QuickBooks, Slack & Google Sheets",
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

/**
 * Institutional split-screen Sign-In view.
 * - Left column: distraction-free credential surface (no background motion).
 * - Right column: AuditShowcasePanel (hidden below lg).
 * - Top-right corner: restrained low-profile White / Dark theme utility control.
 */
export function SignIn({ onSignedIn, onBackToLanding }: SignInProps) {
  const [tab, setTab] = useState<AuthTab>("signin");
  const typedCapability = useTypewriter(LEDGEWISE_CAPABILITIES);
  const [companyName, setCompanyName] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState(
    () => localStorage.getItem("auditflow_remember_email") || ""
  );
  const [password, setPassword] = useState("");
  const [rememberMe, setRememberMe] = useState(() =>
    Boolean(localStorage.getItem("auditflow_remember_email"))
  );
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [infoNotice, setInfoNotice] = useState<string | null>(null);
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
    setInfoNotice(null);
    setLoading(true);
    try {
      const cleanEmail = email.trim();
      if (rememberMe && cleanEmail) {
        localStorage.setItem("auditflow_remember_email", cleanEmail);
      } else {
        localStorage.removeItem("auditflow_remember_email");
      }

      const user =
        tab === "signin"
          ? await signIn(cleanEmail, password)
          : await signUp({
              company_name: companyName.trim(),
              name: name.trim(),
              email: cleanEmail,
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
    setInfoNotice(null);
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

  const handleForgotPassword = () => {
    // TODO: Wire to POST /auth/forgot-password once password-reset email flow is enabled
    setError(null);
    setInfoNotice(
      "Contact your workspace Admin in Settings → Team & Roles to reset your password."
    );
  };

  const handleEnterpriseSso = () => {
    // TODO: Wire to SAML / OIDC SSO redirect endpoint when enterprise SSO is configured
    setError(null);
    setInfoNotice(
      "Enterprise SSO is available for organization workspaces. Sign in with your work email or contact your Admin."
    );
  };

  return (
    <div className="relative grid min-h-screen bg-white dark:bg-[#071324] lg:grid-cols-2">
      {/* Far Top-Right Theme Utility Control */}
      <button
        type="button"
        onClick={() => setDark((d) => !d)}
        aria-label="Toggle theme"
        className="fixed right-6 top-5 z-30 inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white/90 px-2.5 py-1.5 text-xs font-medium text-slate-600 backdrop-blur-sm transition-colors duration-150 hover:border-slate-300 hover:text-slate-900 dark:border-white/15 dark:bg-[#0B1F3A]/90 dark:text-slate-300 dark:hover:border-white/25 dark:hover:text-white"
      >
        {dark ? (
          <Sun className="h-3.5 w-3.5 text-slate-300" />
        ) : (
          <Moon className="h-3.5 w-3.5 text-slate-500" />
        )}
        <span>{dark ? "White" : "Dark"}</span>
      </button>

      {/* Left Column: Calm, Distraction-Free Credential Panel */}
      <div className="flex flex-col justify-between bg-white px-6 py-7 dark:bg-[#071324] sm:px-10 lg:px-14">
        {/* Brand Header */}
        <div className="flex items-center justify-between gap-2.5">
          <div className="flex items-center gap-2.5">
            <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#0B1F3A] text-white dark:bg-[#0F766E]">
              <Landmark className="h-5 w-5 text-[#14B8A6] dark:text-white" />
            </div>
            <div className="flex items-center gap-2">
              <span className="text-lg font-bold tracking-tight text-slate-900 dark:text-white">
                Ledgewise
              </span>
              <span className="rounded border border-slate-200 bg-slate-50 px-1.5 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-slate-600 dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-slate-300">
                AP Controls
              </span>
            </div>
          </div>
          {onBackToLanding && (
            <button
              type="button"
              onClick={onBackToLanding}
              className="text-xs font-semibold text-slate-500 hover:text-[#0F766E] dark:text-slate-400 dark:hover:text-[#14B8A6]"
            >
              &larr; Overview
            </button>
          )}
        </div>

        {/* Form Container */}
        <div className="mx-auto my-8 w-full max-w-md space-y-5">
          <div>
            <h1 className="text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
              {tab === "signin" ? "Sign in to your ledger" : "Create company workspace"}
            </h1>
            <div className="mt-1.5 flex min-h-[2.25rem] items-center">
              <p className="text-xs font-medium text-[#0F766E] dark:text-[#14B8A6] sm:text-sm">
                <span>{typedCapability}</span>
                <span
                  aria-hidden="true"
                  className="ml-0.5 inline-block h-3.5 w-0.5 animate-pulse bg-[#0F766E] align-middle dark:bg-[#14B8A6]"
                />
              </p>
            </div>
          </div>

          {/* Auth Card */}
          <div className="overflow-hidden rounded-xl border border-slate-200 bg-white shadow-sm dark:border-[#1E3352] dark:bg-[#0B192E]">
            {/* Mode Tabs */}
            <div className="grid grid-cols-2 border-b border-slate-200 bg-slate-50/70 dark:border-[#1E3352] dark:bg-[#081426]">
              <button
                type="button"
                onClick={() => {
                  setTab("signin");
                  setError(null);
                  setInfoNotice(null);
                }}
                className={`border-b-2 py-3 text-sm font-semibold transition-colors duration-150 ${
                  tab === "signin"
                    ? "border-[#0F766E] bg-white text-[#0F766E] dark:border-[#14B8A6] dark:bg-[#0B192E] dark:text-[#14B8A6]"
                    : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
                }`}
              >
                Sign in
              </button>
              <button
                type="button"
                onClick={() => {
                  setTab("signup");
                  setError(null);
                  setInfoNotice(null);
                }}
                className={`border-b-2 py-3 text-sm font-semibold transition-colors duration-150 ${
                  tab === "signup"
                    ? "border-[#0F766E] bg-white text-[#0F766E] dark:border-[#14B8A6] dark:bg-[#0B192E] dark:text-[#14B8A6]"
                    : "border-transparent text-slate-600 hover:text-slate-900 dark:text-slate-400 dark:hover:text-slate-200"
                }`}
              >
                Create account
              </button>
            </div>

            <form onSubmit={handleSubmit} className="space-y-4 p-6">
              {error && (
                <div className="flex items-start gap-2 rounded-lg border border-red-200 bg-red-50 p-3 text-xs font-medium text-[#DC2626] dark:border-red-900/60 dark:bg-red-950/40 dark:text-red-300">
                  <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{error}</span>
                </div>
              )}

              {infoNotice && (
                <div className="flex items-start gap-2 rounded-lg border border-blue-200 bg-blue-50 p-3 text-xs font-medium text-[#2563EB] dark:border-blue-800/60 dark:bg-blue-950/40 dark:text-blue-300">
                  <CheckCircle2 className="mt-0.5 h-4 w-4 shrink-0" />
                  <span>{infoNotice}</span>
                </div>
              )}

              {tab === "signup" && (
                <>
                  <div>
                    <label
                      htmlFor="signup-company"
                      className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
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
                        className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-9 pr-3 text-sm text-slate-900 transition-colors duration-150 focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/20 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-[#3B82F6]"
                      />
                    </div>
                  </div>

                  <div>
                    <label
                      htmlFor="signup-name"
                      className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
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
                      className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 transition-colors duration-150 focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/20 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-[#3B82F6]"
                    />
                  </div>
                </>
              )}

              <div>
                <label
                  htmlFor="auth-email"
                  className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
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
                  className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 transition-colors duration-150 focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/20 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-[#3B82F6]"
                />
              </div>

              <div>
                <div className="flex items-center justify-between">
                  <label
                    htmlFor="auth-password"
                    className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
                  >
                    Password
                  </label>
                  {tab === "signin" && (
                    <button
                      type="button"
                      onClick={handleForgotPassword}
                      className="text-xs font-semibold text-[#2563EB] hover:underline dark:text-[#3B82F6]"
                    >
                      Forgot password?
                    </button>
                  )}
                </div>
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
                    className="w-full rounded-lg border border-slate-300 bg-white py-2 pl-3 pr-10 text-sm text-slate-900 transition-colors duration-150 focus:border-[#2563EB] focus:outline-none focus:ring-2 focus:ring-[#2563EB]/20 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-[#3B82F6]"
                  />
                  <button
                    type="button"
                    onClick={() => setShowPassword((prev) => !prev)}
                    aria-label={showPassword ? "Hide password" : "Show password"}
                    className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-slate-400 hover:text-slate-700 dark:hover:text-slate-200"
                  >
                    {showPassword ? (
                      <EyeOff className="h-4 w-4" />
                    ) : (
                      <Eye className="h-4 w-4" />
                    )}
                  </button>
                </div>
              </div>

              {tab === "signin" && (
                <label className="flex cursor-pointer items-center gap-2 text-xs text-slate-600 dark:text-slate-400">
                  <input
                    type="checkbox"
                    checked={rememberMe}
                    onChange={(e) => setRememberMe(e.target.checked)}
                    className="h-3.5 w-3.5 rounded border-slate-300 text-[#0F766E] focus:ring-[#2563EB] dark:border-[#1E3352] dark:bg-[#071324]"
                  />
                  <span>Remember my work email on this device</span>
                </label>
              )}

              <button
                type="submit"
                disabled={loading}
                className="flex w-full items-center justify-center gap-2 rounded-lg bg-[#0F766E] px-4 py-2.5 text-sm font-semibold text-white shadow-xs transition-all duration-150 hover:bg-[#0D625B] active:scale-[0.99] disabled:opacity-50 dark:bg-[#14B8A6] dark:text-[#071324] dark:hover:bg-[#0D9488]"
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
                      ? "Sign in"
                      : "Create Company Workspace"}
                </span>
              </button>

              {tab === "signin" && (
                <button
                  type="button"
                  onClick={handleEnterpriseSso}
                  className="flex w-full items-center justify-center gap-2 rounded-lg border border-slate-200 bg-slate-50 px-4 py-2.5 text-xs font-semibold text-slate-700 transition-colors duration-150 hover:border-slate-300 hover:bg-slate-100 dark:border-[#1E3352] dark:bg-[#081426] dark:text-slate-200 dark:hover:bg-[#10223D]"
                >
                  <KeyRound className="h-3.5 w-3.5 text-[#2563EB] dark:text-[#3B82F6]" />
                  <span>Continue with Enterprise SSO</span>
                </button>
              )}

              {tab === "signup" && (
                <p className="text-center text-[11px] text-slate-500 dark:text-slate-400">
                  Invite team members and manage Reviewer &amp; Uploader permissions in Settings.
                </p>
              )}
            </form>
          </div>

          {/* Quick Guest Workspace */}
          <div className="rounded-xl border border-slate-200 bg-slate-50/70 p-4 dark:border-[#1E3352] dark:bg-[#0B192E]">
            <div className="flex items-center justify-between gap-3">
              <div>
                <div className="text-xs font-semibold text-slate-900 dark:text-white">
                  Quick Workspace Access
                </div>
                <p className="mt-0.5 text-xs text-slate-500 dark:text-slate-400">
                  Open a private temporary workspace without creating an account.
                </p>
              </div>
              <button
                type="button"
                disabled={loading}
                onClick={handleInstantWorkspace}
                className="inline-flex shrink-0 items-center gap-1.5 rounded-lg border border-slate-300 bg-white px-3 py-2 text-xs font-semibold text-slate-800 transition-colors duration-150 hover:border-[#2563EB] hover:text-[#2563EB] disabled:opacity-50 dark:border-[#1E3352] dark:bg-[#071324] dark:text-slate-200 dark:hover:border-[#3B82F6] dark:hover:text-[#3B82F6]"
              >
                <span>Open Workspace</span>
                <ArrowRight className="h-3.5 w-3.5" />
              </button>
            </div>
          </div>
        </div>

        {/* Bottom Trust Footer */}
        <div className="flex items-center justify-center gap-1.5 text-xs text-slate-500 dark:text-slate-400">
          <ShieldCheck className="h-3.5 w-3.5 text-[#0F766E] dark:text-[#14B8A6]" />
          <span>Role-based access • Private company ledgers • Complete audit trail</span>
        </div>
      </div>

      {/* Right Column: Institutional Animated Showcase */}
      <AuditShowcasePanel />
    </div>
  );
}
