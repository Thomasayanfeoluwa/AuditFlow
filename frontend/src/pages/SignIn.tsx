import { useState } from "react";
import { AlertCircle, FileSearch, Loader2, LogIn } from "lucide-react";
import { signIn, User } from "../api/client";

interface SignInProps {
  onSignedIn: (user: User) => void;
}

const DEMO_ACCOUNTS = [
  {
    name: "Amara Okafor",
    role: "Admin",
    email: "amara@auditflow.demo",
    pass: "admin123",
    desc: "Full access, duplicate override, audit log & settings",
  },
  {
    name: "Daniel Mensah",
    role: "Reviewer",
    email: "daniel@auditflow.demo",
    pass: "reviewer123",
    desc: "Review flagged invoices, modify, approve or reject",
  },
  {
    name: "Grace Bello",
    role: "Uploader",
    email: "grace@auditflow.demo",
    pass: "uploader123",
    desc: "Upload single or batch files and track own uploads",
  },
];

export function SignIn({ onSignedIn }: SignInProps) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [loading, setLoading] = useState(false);
  const [error, setError] = useState<string | null>(null);

  const handleSubmit = async (e: React.FormEvent) => {
    e.preventDefault();
    setError(null);
    setLoading(true);
    try {
      const res = await signIn(email.trim(), password);
      onSignedIn(res.user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Sign in failed. Please try again."
      );
    } finally {
      setLoading(false);
    }
  };

  const handleDemoFill = async (demoEmail: string, demoPass: string) => {
    setEmail(demoEmail);
    setPassword(demoPass);
    setError(null);
    setLoading(true);
    try {
      const res = await signIn(demoEmail, demoPass);
      onSignedIn(res.user);
    } catch (err) {
      setError(
        err instanceof Error ? err.message : "Could not reach server."
      );
    } finally {
      setLoading(false);
    }
  };

  return (
    <div className="flex min-h-screen items-center justify-center bg-slate-50 px-4 py-12 dark:bg-slate-950">
      <div className="w-full max-w-md space-y-6">
        <div className="text-center">
          <div className="mx-auto flex h-12 w-12 items-center justify-center rounded-xl bg-indigo-600 text-white shadow-md">
            <FileSearch className="h-6 w-6" />
          </div>
          <h1 className="mt-4 text-2xl font-bold tracking-tight text-slate-900 dark:text-white">
            Sign in to AuditFlow
          </h1>
          <p className="mt-1 text-sm text-slate-600 dark:text-slate-400">
            Automated document reading with double-checked safety rules
          </p>
          <span className="mt-3 inline-block rounded-full border border-amber-200 bg-amber-50 px-3 py-0.5 text-xs font-medium text-amber-800 dark:border-amber-800 dark:bg-amber-950/50 dark:text-amber-300">
            Showcase environment — Demo data only
          </span>
        </div>

        <form
          onSubmit={handleSubmit}
          className="space-y-4 rounded-2xl border border-slate-200 bg-white p-6 shadow-sm dark:border-slate-800 dark:bg-slate-900"
        >
          {error && (
            <div className="flex items-start gap-2 rounded-lg border border-rose-200 bg-rose-50 p-3 text-xs font-medium text-rose-800 dark:border-rose-900 dark:bg-rose-950/40 dark:text-rose-300">
              <AlertCircle className="mt-0.5 h-4 w-4 shrink-0" />
              <span>{error}</span>
            </div>
          )}

          <div>
            <label
              htmlFor="signin-email"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
            >
              Email
            </label>
            <input
              id="signin-email"
              type="email"
              required
              value={email}
              onChange={(e) => setEmail(e.target.value)}
              placeholder="name@auditflow.demo"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
          </div>

          <div>
            <label
              htmlFor="signin-password"
              className="block text-xs font-semibold uppercase tracking-wide text-slate-700 dark:text-slate-300"
            >
              Password
            </label>
            <input
              id="signin-password"
              type="password"
              required
              value={password}
              onChange={(e) => setPassword(e.target.value)}
              placeholder="••••••••"
              className="mt-1.5 w-full rounded-lg border border-slate-300 bg-white px-3 py-2 text-sm text-slate-900 focus:border-indigo-500 focus:outline-none dark:border-slate-700 dark:bg-slate-950 dark:text-white"
            />
          </div>

          <button
            type="submit"
            disabled={loading}
            className="flex w-full items-center justify-center gap-2 rounded-lg bg-indigo-600 px-4 py-2.5 text-sm font-semibold text-white shadow-sm hover:bg-indigo-700 disabled:opacity-60"
          >
            {loading ? (
              <Loader2 className="h-4 w-4 animate-spin" />
            ) : (
              <LogIn className="h-4 w-4" />
            )}
            <span>{loading ? "Signing in..." : "Sign in"}</span>
          </button>
        </form>

        {/* Quick-sign-in cards for local showcase roles */}
        <div className="rounded-2xl border border-slate-200 bg-white p-4 shadow-sm dark:border-slate-800 dark:bg-slate-900">
          <div className="mb-2.5 text-xs font-semibold uppercase tracking-wide text-slate-500 dark:text-slate-400">
            Quick Demo Sign-In
          </div>
          <div className="space-y-2">
            {DEMO_ACCOUNTS.map((acc) => (
              <button
                key={acc.email}
                type="button"
                disabled={loading}
                onClick={() => handleDemoFill(acc.email, acc.pass)}
                className="flex w-full items-center justify-between rounded-lg border border-slate-200 px-3 py-2 text-left transition-colors hover:border-indigo-300 hover:bg-indigo-50/40 dark:border-slate-800 dark:hover:border-indigo-700 dark:hover:bg-indigo-950/30"
              >
                <div>
                  <div className="text-sm font-semibold text-slate-900 dark:text-white">
                    {acc.name}
                  </div>
                  <div className="text-xs text-slate-500 dark:text-slate-400">
                    {acc.desc}
                  </div>
                </div>
                <span className="rounded-md bg-slate-100 px-2 py-0.5 text-xs font-semibold text-slate-700 dark:bg-slate-800 dark:text-slate-300">
                  {acc.role}
                </span>
              </button>
            ))}
          </div>
        </div>
      </div>
    </div>
  );
}