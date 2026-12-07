import { useEffect, useState } from "react";
import {
  AlertCircle,
  Building2,
  Eye,
  EyeOff,
  FileSearch,
  Loader2,
  LogIn,
  Moon,
  ShieldCheck,
  Sparkles,
  Sun,
} from "lucide-react";

import { signIn, signUp, startSandbox, User } from "../api/client";

interface SignInProps {
  onSignedIn: (user: User) => void;
}

type AuthTab = "signin" | "signup";

export function SignIn({ onSignedIn }: SignInProps) {
  const [tab, setTab] = useState<AuthTab>("signin");
  const [companyName, setCompanyName] = useState("");
  const [name, setName] = useState("");
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [showPassword, setShowPassword] = useState(false);
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [dark, setDark] = useState<boolean>(() => {
    const saved = localStorage.getItem("auditflow_theme");
    return saved ? saved === "dark" : true;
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

  const handleSandbox = async () => {
    setError(null);
    setLoading(true);
    try {
      const user = await startSandbox();
      onSignedIn(user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not launch sandbox workspace."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="relative flex min-h-screen items-center justify-center bg-zinc-50 px-4 py-12 dark:bg-[#09090b]">
      {/* Theme Toggle */}
      <button
        type="button"
        onClick={() => setDark((d) => !d)}
        aria-label="Toggle theme"
        className="absolute right-6 top-6 inline-flex items-center gap-2 rounded-lg border border-zinc-200 bg-white px-3 py-1.5 text-xs font-medium text-zinc-700 shadow-sm hover:bg-zinc-100 dark:border-zinc-800 dark:bg-[#111113] dark:text-zinc-300 dark:hover:bg-zinc-900"
      >
        {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
        <span>{dark ? "Executive Light" : "Dark"}</span>
      </button>

      <div className="w-full max-w-md space-y-6">
        <div className="text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-zinc-900 text-white shadow-sm dark:bg-white dark:text-zinc-950">
            <FileSearch className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-2xl font-bold tracking-tight text-zinc-900 dark:text-white">
            AuditFlow
          </h1>
          <p className="mt-1 text-sm text-zinc-500 dark:text-zinc-400">
            Intelligent invoice verification &amp; dual-reader controls
          </p>
        </div>

        {/* Auth Card */}
        <div className="overflow-hidden rounded-2xl border border-zinc-200/90 bg-white shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
          {/* Mode Tabs */}
          <div className="grid grid-cols-2 border-b border-zinc-200 dark:border-zinc-800">
            <button
              type="button"
              onClick={() => {
                setTab("signin");
                setError(null);
              }}
              className={`py-3 text-sm font-semibold transition-colors ${
                tab === "signin"
                  ? "border-b-2 border-zinc-900 text-zinc-900 dark:border-white dark:text-white"
                  : "text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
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
              className={`py-3 text-sm font-semibold transition-colors ${
                tab === "signup"
                  ? "border-b-2 border-zinc-900 text-zinc-900 dark:border-white dark:text-white"
                  : "text-zinc-500 hover:text-zinc-800 dark:text-zinc-400 dark:hover:text-zinc-200"
              }`}
            >
              Create workspace
            </button>
          </div>

          <form onSubmit={handleSubmit} className="space-y-4 p-6">
            {error && (
              <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-800 dark:border-rose-900/60 dark:bg-rose-950/40 dark:text-rose-300">
                <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
                <span>{error}</span>
              </div>
            )}

            {tab === "signup" && (
              <>
                <div>
                  <label
                    htmlFor="signup-company"
                    className="block text-xs font-semibold uppercase tracking-wide text-zinc-600 dark:text-zinc-400"
                  >
                    Company / Workspace Name
                  </label>
                  <div className="relative mt-1.5">
                    <Building2 className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -tranzinc-y-1/2 text-zinc-400" />
                    <input
                      id="signup-company"
                      type="text"
                      required
                      minLength={2}
                      value={companyName}
                      onChange={(e) => setCompanyName(e.target.value)}
                      placeholder="Acme Logistics Ltd"
                      className="w-full rounded-lg border border-zinc-300 bg-white py-2 pl-9 pr-3 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none dark:border-zinc-800 dark:bg-[#09090b] dark:text-white dark:focus:border-zinc-400"
                    />
                  </div>
                </div>

                <div>
                  <label
                    htmlFor="signup-name"
                    className="block text-xs font-semibold uppercase tracking-wide text-zinc-600 dark:text-zinc-400"
                  >
                    Your Full Name (Workspace Admin)
                  </label>
                  <input
                    id="signup-name"
                    type="text"
                    required
                    minLength={2}
                    value={name}
                    onChange={(e) => setName(e.target.value)}
                    placeholder="Alex Taylor"
                    className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none dark:border-zinc-800 dark:bg-[#09090b] dark:text-white dark:focus:border-zinc-400"
                  />
                </div>
              </>
            )}

            <div>
              <label
                htmlFor="auth-email"
                className="block text-xs font-semibold uppercase tracking-wide text-zinc-600 dark:text-zinc-400"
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
                className="mt-1.5 w-full rounded-lg border border-zinc-300 bg-white px-3 py-2 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none dark:border-zinc-800 dark:bg-[#09090b] dark:text-white dark:focus:border-zinc-400"
              />
            </div>

            <div>
              <label
                htmlFor="auth-password"
                className="block text-xs font-semibold uppercase tracking-wide text-zinc-600 dark:text-zinc-400"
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
                  className="w-full rounded-lg border border-zinc-300 bg-white py-2 pl-3 pr-10 text-sm text-zinc-900 focus:border-zinc-900 focus:outline-none dark:border-zinc-800 dark:bg-[#09090b] dark:text-white dark:focus:border-zinc-400"
                />
                <button
                  type="button"
                  onClick={() => setShowPassword((prev) => !prev)}
                  aria-label={showPassword ? "Hide password" : "Show password"}
                  className="absolute right-2.5 top-1/2 -translate-y-1/2 rounded p-1 text-zinc-400 hover:text-zinc-700 dark:hover:text-zinc-200"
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
              className="flex w-full items-center justify-center gap-2 rounded-lg bg-zinc-900 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-zinc-800 disabled:opacity-50 dark:bg-white dark:text-zinc-950 dark:hover:bg-zinc-200"
            >
              {loading ? (
                <Loader2 className="h-4 w-4 animate-spin" />
              ) : (
                <LogIn className="h-4 w-4" />
              )}
              <span>
                {loading
                  ? "Authenticating..."
                  : tab === "signin"
                    ? "Sign in"
                    : "Create Admin Workspace (3 Free Uses)"}
              </span>
            </button>

            {tab === "signup" && (
              <p className="text-center text-[11px] text-zinc-500 dark:text-zinc-400">
                Includes an isolated workspace with up to 3 free upload actions.
                You can create Reviewer &amp; Uploader staff accounts inside Settings.
              </p>
            )}
          </form>
        </div>

        {/* Isolated Sandbox Trial */}
        <div className="rounded-2xl border border-zinc-200/80 bg-white p-4 shadow-sm dark:border-zinc-800 dark:bg-[#111113]">
          <div className="flex items-center justify-between gap-3">
            <div>
              <div className="flex items-center gap-1.5 text-xs font-semibold text-zinc-900 dark:text-white">
                <Sparkles className="h-3.5 w-3.5 text-emerald-500" />
                <span>Evaluating AuditFlow?</span>
              </div>
              <p className="mt-0.5 text-xs text-zinc-500 dark:text-zinc-400">
                Start an isolated 3-use sandbox workspace with synthetic data only.
              </p>
            </div>
            <button
              type="button"
              disabled={loading}
              onClick={handleSandbox}
              className="shrink-0 rounded-lg border border-zinc-300 bg-zinc-50 px-3 py-2 text-xs font-semibold text-zinc-800 hover:bg-zinc-100 disabled:opacity-50 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200 dark:hover:bg-zinc-800"
            >
              Launch Sandbox
            </button>
          </div>
        </div>

        <div className="flex items-center justify-center gap-1.5 text-xs text-zinc-500 dark:text-zinc-500">
          <ShieldCheck className="h-3.5 w-3.5" />
          <span>Isolated workspaces • Synthetic demo data only</span>
        </div>
      </div>
    </div>
  );
}