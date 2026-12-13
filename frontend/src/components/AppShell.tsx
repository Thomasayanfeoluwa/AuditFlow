import { useEffect, useRef, useState } from "react";
import { NavLink, Outlet, useNavigate } from "react-router-dom";
import {
  BarChart3,
  CheckSquare,
  Crown,
  Download,
  GitBranch,
  HelpCircle,
  Inbox,
  Landmark,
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
  { to: "/chat", label: "Assistant", Icon: MessageSquare, minRole: "uploader" },
  { to: "/dashboard", label: "Dashboard", Icon: BarChart3, minRole: "reviewer" },
  { to: "/downloads", label: "Exports", Icon: Download, minRole: "reviewer" },
  { to: "/settings", label: "Settings", Icon: Settings, minRole: "admin" },
  { to: "/audit", label: "Audit Trail", Icon: ShieldAlert, minRole: "admin" },
  { to: "/help", label: "Help & FAQ", Icon: HelpCircle, minRole: "uploader" },
];

export function AppShell({ user, onSignOut }: AppShellProps) {
  const navigate = useNavigate();
  const searchInputRef = useRef<HTMLInputElement>(null);
  const [searchTerm, setSearchTerm] = useState("");
  const [mobileMenuOpen, setMobileMenuOpen] = useState(false);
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
    <div className="flex h-full flex-col justify-between bg-white px-3 py-4 dark:bg-[#0B192E]">
      <div>
        <div className="mb-6 flex items-center gap-2.5 px-2">
          <div className="flex h-9 w-9 items-center justify-center rounded-lg bg-[#0B1F3A] text-white shadow-xs dark:bg-[#0F766E]">
            <Landmark className="h-5 w-5 text-[#14B8A6] dark:text-white" />
          </div>
          <div className="min-w-0">
            <div className="truncate text-sm font-bold tracking-tight text-slate-900 dark:text-white">
              Ledgewise
            </div>
            <div className="truncate text-[11px] font-medium text-slate-500 dark:text-slate-400">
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
                `flex items-center gap-3 rounded-lg px-3 py-2 text-sm font-medium transition-colors duration-150 ${
                  isActive
                    ? "bg-[#0F766E] text-white shadow-xs dark:bg-[#14B8A6] dark:text-[#071324] dark:font-semibold"
                    : "text-slate-600 hover:bg-slate-100 hover:text-slate-900 dark:text-slate-300 dark:hover:bg-[#10223D] dark:hover:text-white"
                }`
              }
            >
              <Icon className="h-4 w-4 shrink-0" />
              <span>{label}</span>
            </NavLink>
          ))}
        </nav>
      </div>

      <div className="space-y-3 border-t border-slate-200 pt-4 dark:border-[#1E3352]">
        {/* Workspace Plan / Allowance */}
        <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3 dark:border-[#1E3352] dark:bg-[#081426]">
          {isUnrestricted ? (
            <div className="flex items-center gap-1.5 text-xs font-semibold text-[#0F766E] dark:text-[#14B8A6]">
              <Crown className="h-3.5 w-3.5 shrink-0" />
              <span>Workspace • Unlimited</span>
            </div>
          ) : (
            <div>
              <div className="flex items-center justify-between text-[11px] font-medium text-slate-600 dark:text-slate-400">
                <span>Document allowance</span>
                <span className="font-semibold tabular-nums text-slate-900 dark:text-slate-200">
                  {used} / {limit}
                </span>
              </div>
              <div className="mt-1.5 h-1.5 w-full overflow-hidden rounded-full bg-slate-200 dark:bg-[#1E3352]">
                <div
                  className={`h-full rounded-full transition-all ${
                    used >= limit
                      ? "bg-[#DC2626]"
                      : used === limit - 1
                        ? "bg-[#B45309]"
                        : "bg-[#0F766E] dark:bg-[#14B8A6]"
                  }`}
                  style={{ width: `${pct}%` }}
                />
              </div>
            </div>
          )}
        </div>

        {/* User Card */}
        <div className="rounded-lg border border-slate-200/80 bg-slate-50/70 p-3 dark:border-[#1E3352] dark:bg-[#081426]">
          <div className="truncate text-xs font-semibold text-slate-900 dark:text-white">
            {user.name}
          </div>
          <div className="mt-0.5 truncate text-[11px] text-slate-500 dark:text-slate-400">
            {user.email}
          </div>
          <span className="mt-2 inline-block rounded border border-slate-200 bg-white px-2 py-0.5 text-[10px] font-semibold uppercase tracking-wider text-[#0F766E] dark:border-[#1E3352] dark:bg-[#0B192E] dark:text-[#14B8A6]">
            {user.role}
          </span>
        </div>

        <button
          type="button"
          onClick={handleLogout}
          className="flex w-full items-center gap-2 rounded-lg px-3 py-2 text-sm font-medium text-slate-600 hover:bg-rose-50 hover:text-rose-700 dark:text-slate-300 dark:hover:bg-rose-950/40 dark:hover:text-rose-300"
        >
          <LogOut className="h-4 w-4" />
          <span>Sign out</span>
        </button>
      </div>
    </div>
  );

  return (
    <div className="flex min-h-screen bg-[#F8FAFC] dark:bg-[#071324]">
      {/* Desktop Sidebar */}
      <aside className="hidden w-64 shrink-0 border-r border-slate-200 dark:border-[#1E3352] md:block">
        <div className="sticky top-0 h-screen">{sidebarContent}</div>
      </aside>

      {/* Mobile Drawer */}
      {mobileMenuOpen && (
        <div className="fixed inset-0 z-50 flex md:hidden">
          <div
            className="fixed inset-0 bg-black/60 backdrop-blur-xs"
            onClick={() => setMobileMenuOpen(false)}
          />
          <div className="relative z-10 w-64 border-r border-slate-200 dark:border-[#1E3352]">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(false)}
              className="absolute right-3 top-4 rounded-md p-1 text-slate-500 hover:bg-slate-100 dark:hover:bg-slate-800"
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
        <header className="sticky top-0 z-30 flex h-14 items-center justify-between gap-4 border-b border-slate-200 bg-white/95 px-4 backdrop-blur-md dark:border-[#1E3352] dark:bg-[#0B192E]/95 sm:px-6">
          <div className="flex flex-1 items-center gap-3">
            <button
              type="button"
              onClick={() => setMobileMenuOpen(true)}
              className="rounded-lg p-2 text-slate-600 hover:bg-slate-100 dark:text-slate-300 dark:hover:bg-[#10223D] md:hidden"
              aria-label="Open navigation"
            >
              <Menu className="h-5 w-5" />
            </button>

            <form onSubmit={handleSearchSubmit} className="relative w-full max-w-md">
              <Search className="pointer-events-none absolute left-3 top-1/2 h-4 w-4 -translate-y-1/2 text-slate-400" />
              <input
                ref={searchInputRef}
                type="search"
                value={searchTerm}
                onChange={(e) => setSearchTerm(e.target.value)}
                placeholder="Search vendor, invoice #, or filename... (press /)"
                className="w-full rounded-lg border border-slate-200 bg-slate-50 py-1.5 pl-9 pr-3 text-sm text-slate-900 placeholder:text-slate-400 transition-colors duration-150 focus:border-[#2563EB] focus:bg-white focus:outline-none focus:ring-2 focus:ring-[#2563EB]/20 dark:border-[#1E3352] dark:bg-[#071324] dark:text-white dark:focus:border-[#3B82F6]"
              />
            </form>
          </div>

          <div className="flex items-center gap-2.5">
            <button
              type="button"
              onClick={() => setDark((d) => !d)}
              aria-label="Toggle color theme"
              className="inline-flex items-center gap-1.5 rounded-md border border-slate-200 bg-white px-2.5 py-1.5 text-xs font-medium text-slate-600 transition-colors duration-150 hover:border-slate-300 hover:text-slate-900 dark:border-[#1E3352] dark:bg-[#081426] dark:text-slate-300 dark:hover:border-slate-600 dark:hover:text-white"
            >
              {dark ? (
                <Sun className="h-3.5 w-3.5 text-slate-300" />
              ) : (
                <Moon className="h-3.5 w-3.5 text-slate-500" />
              )}
              <span className="hidden sm:inline">
                {dark ? "White" : "Dark"}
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