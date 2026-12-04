import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  BarChart3,
  CheckSquare,
  Crown,
  Download,
  FileSearch,
  GitBranch,
  Inbox,
  LogOut,
  Menu,
  MessageSquare,
  Moon,
  Search,
  Settings,
  ShieldAlert,
  Sun,
  X,
} from "lucide-react";
import { clearSession, Role, User } from "../api/client";

interface AppShellProps {
  user: User;
  onSignOut: () => void;
}

interface NavItem {
  to: string;
  label: string;
  Icon: typeof Inbox;
  minRole: Role;
}

const ROLE_ORDER: Record<Role, number> = {
  uploader: 1,
  reviewer: 2,
  admin: 3,
};

const NAV_ITEMS: NavItem[] = [
  { to: "/inbox", label: "Inbox", Icon: Inbox, minRole: "uploader" },
  { to: "/review", label: "Review Queue", Icon: CheckSquare, minRole: "reviewer" },
  { to: "/pipeline", label: "Pipeline", Icon: GitBranch, minRole: "reviewer" },
  { to: "/chat", label: "Chat", Icon: MessageSquare, minRole: "uploader" },
  { to: "/dashboard", label: "Dashboard", Icon: BarChart3, minRole: "reviewer" },
  { to: "/downloads", label: "Downloads", Icon: Download, minRole: "reviewer" },
  { to: "/settings", label: "Settings", Icon: Settings, minRole: "admin" },
  { to: "/audit", label: "Audit Trail", Icon: ShieldAlert, minRole: "admin" },
];

export function AppShell({ user, onSignOut }: AppShellProps) {
  const navigate = useNavigate();
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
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

  useEffect(() => {
    const onKeyDown = (e: KeyboardEvent) => {
      const target = e.target as HTMLElement | null;
      const isInput =
        target?.tagName === "INPUT" ||
        target?.tagName === "TEXTAREA" ||
        target?.isContentEditable;
      if (!isInput && e.key === "/") {
        e.preventDefault();
        searchInputRef.current?.focus();
      }
    };
    window.addEventListener("keydown", onKeyDown);
    return () => window.removeEventListener("keydown", onKeyDown);
  }, []);

  const visibleNav = NAV_ITEMS.filter(
    (item) => ROLE_ORDER[user.role] >= ROLE_ORDER[item.minRole]
  );

  const handleSearchSubmit = (e: React.FormEvent) => {
    e.preventDefault();
    const q = searchTerm.trim();
    navigate(q ? `/inbox?search=${encodeURIComponent(q)}` : "/inbox");
  };

  const handleLogout = () => {
    clearSession();
    onSignOut();
  };

  const usage = user.usage;
  const used = usage?.usage_count ?? 0;
  const limit = usage?.usage_limit ?? 3;
  const isUnrestricted = Boolean(usage?.is_unrestricted || user.is_creator);
  const pct = limit ? Math.min(100, Math.round((used / limit) * 100)) : 0;

  const sidebarContent = (
    <div className="flex h-full flex-col justify-between bg-white px-3 py-4 dark:bg-[#111113]">
      <div>
        <div className="mb-5 flex items-center gap-2.5 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-zinc-900 text-white shadow-sm dark:bg-white dark:text-zinc-950">
            <FileSearch className="h-5 w-5" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-bold tracking-tight text-zinc-900 dark:text-white">
              AuditFlow
            </div>
            <div className="truncate text-[11px] text-zinc-500 dark:text-zinc-400">
              {usage?.company_name || "Workspace"}
            </div>
          </div>
        </div>

        <nav className="space-y-1" aria-label="Main navigation">
          {visibleNav.map(({ to, label, Icon }) => (
            <NavLink
              key={to}
              to={to}
              onClick={() => setMobileMenuOpen(false)}
              className={({ isActive }) =>
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors ${
                  isActive
                    ? "bg-zinc-900 text-white dark:bg-zinc-800 dark:text-white"
                    : "text-zinc-600 hover:bg-zinc-100 hover:text-zinc-900 dark:text-zinc-400 dark:hover:bg-zinc-900 dark:hover:text-zinc-100"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="space-y-3 border-t border-zinc-200 pt-4 dark:border-zinc-800">
        {/* Workspace Usage Meter */}
        <div className="rounded-xl border border-zinc-200 bg-zinc-50 p-3 dark:border-zinc-800 dark:bg-[#09090b]">
          {isUnrestricted ? (
            <div className="flex items-center gap-1.5 text-xs font-semibold text-emerald-700 dark:text-emerald-400">
              <Crown className="h-3.5 w-3.5 shrink-0" />
              <span>Creator • Unrestricted</span>
            </div>
          ) : (
            <div>
              <div className="flex items-center justify-between text-[11px] font-medium text-zinc-600 dark:text-zinc-400">
                <span>Free tier usage</span>
                <span className="font-semibold text-zinc-900 dark:text-zinc-200">
                  {used} / {limit}
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-zinc-200 dark:bg-zinc-800">
                <div
                  className={`h-full rounded-full transition-all ${
                    used >= limit
                      ? "bg-rose-500"
                      : used === limit - 1
                        ? "bg-amber-500"
                        : "bg-emerald-500"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          )}
        </div>

        {/* User Card */}
        <div className="rounded-xl border border-zinc-200/80 bg-zinc-50/70 p-3 dark:border-zinc-800 dark:bg-[#09090b]">
          <div className="truncate text-xs font-semibold text-zinc-900 dark:text-white">
            {user.name}
          </div>
          <div className="mt-0.5 truncate text-[11px] text-zinc-500 dark:text-zinc-400">
            {user.email}
          </div>
          <span className="mt-2 inline-block rounded-md border border-zinc-200 bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-zinc-800 dark:border-zinc-700 dark:bg-zinc-900 dark:text-zinc-200">
            {user.role}
          </span>
        </div>

        <button
          type="button"
          onClick={handleLogout}
          className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-zinc-600 hover:bg-rose-50 hover:text-rose-700 dark:text-zinc-400 dark:hover:bg-rose-950/40 dark:hover:text-rose-300"
        >
          <LogOut className="h-4 w-4" />
          <span>Sign out</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-zinc-50 dark:bg-[#09090b]">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-zinc-200/90 dark:border-zinc-800 md:block">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-xs"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-10 w-64 border-r border-zinc-200 dark:border-zinc-800">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              className="absolute right-3 top-4 rounded-md p-1 text-zinc-500 hover:bg-zinc-100 dark:hover:bg-zinc-800"
              aria-label="Close navigation"
            >
              <X className="h-5 w-5" />
            </button>
            {sidebarContent}
          </div>
        </div>
      )}

      {/* Main Content */}
      <div className="flex min-w-0 flex-1 flex-col">
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-zinc-200/90 bg-white/90 px-4 backdrop-blur-md dark:border-zinc-800 dark:bg-[#09090b]/90 sm:px-6">
          <div className="flex flex-1 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-lg p-2 text-zinc-600 hover:bg-zinc-100 dark:text-zinc-300 dark:hover:bg-zinc-900 md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>

            <form onSubmit={handleSearchSubmit} className="relative w-full max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -tranzinc-y-1/2 text-zinc-400" />
              <input
                ref={searchInputRef}
                type="search"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search vendor, invoice #, or filename... (press /)"
                className="w-full rounded-lg border border-zinc-200 bg-zinc-50 py-1.5 pl-9 pr-3 text-sm text-zinc-900 placeholder:text-zinc-400 focus:border-zinc-900 focus:bg-white focus:outline-none dark:border-zinc-800 dark:bg-[#111113] dark:text-white dark:focus:border-zinc-500"
              />
            </form>
          </div>

          <div className="flex items-center gap-2.5">
            <span className="hidden rounded-full border border-amber-200 bg-amber-50 px-2.5 py-0.5 text-[11px] font-medium text-amber-800 dark:border-amber-900/60 dark:bg-amber-950/40 dark:text-amber-300 sm:inline-flex">
              Demo data only
            </span>

            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle color theme"
              className="inline-flex items-center gap-1.5 rounded-lg border border-zinc-200 bg-white px-2.5 py-1.5 text-xs font-medium text-zinc-700 hover:bg-zinc-100 dark:border-zinc-800 dark:bg-[#111113] dark:text-zinc-300 dark:hover:bg-zinc-900"
            >
              {dark ? <Sun className="h-3.5 w-3.5" /> : <Moon className="h-3.5 w-3.5" />}
              <span className="hidden sm:inline">
                {dark ? "Light" : "Obsidian"}
              </span>
            </button>
          </div>
        </header>

        <main className="flex-1 p-4 sm:p-6">
          <Outlet />
        </main>
      </div>
    </div>
  );
}