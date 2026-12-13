import { useCallback, useEffect, useState } from "react";
import { BrowserRouter, Navigate, Route, Routes } from "react-router-dom";
import {
  clearSession,
  fetchMe,
  getStoredToken,
  getStoredUser,
  Role,
  User,
} from "./api/client";
import { AppShell } from "./components/AppShell";
import { Audit } from "./pages/Audit";
import { Chat } from "./pages/Chat";
import { Dashboard } from "./pages/Dashboard";
import { Downloads } from "./pages/Downloads";
import { Help } from "./pages/Help";
import { Inbox } from "./pages/Inbox";
import { Landing } from "./pages/Landing";
import { Pipeline } from "./pages/Pipeline";
import { Review } from "./pages/Review";
import { Settings } from "./pages/Settings";
import { SignIn } from "./pages/SignIn";

const ROLE_ORDER: Record<Role, number> = {
  uploader: 1,
  reviewer: 2,
  admin: 3,
};

function RequireRole({
  user,
  minRole,
  children,
}: {
  user: User;
  minRole: Role;
  children: JSX.Element;
}) {
  if (ROLE_ORDER[user.role] < ROLE_ORDER[minRole]) {
    return <Navigate to="/inbox" replace />;
  }
  return children;
}

// Phase 14B: Vercel PR Preview Verification
export function App() {
  const [user, setUser] = useState<User | null>(() => getStoredUser());
  const [checking, setChecking] = useState<boolean>(() => Boolean(getStoredToken()));
  const [showAuth, setShowAuth] = useState(false);

  const refreshUser = useCallback(async () => {
    try {
      const fresh = await fetchMe();
      setUser(fresh);
    } catch {
      clearSession();
      setUser(null);
    }
  }, []);

  useEffect(() => {
    const token = getStoredToken();
    if (!token) {
      setChecking(false);
      return;
    }
    fetchMe()
      .then((u) => {
        setUser(u);
        setChecking(false);
      })
      .catch(() => {
        clearSession();
        setUser(null);
        setChecking(false);
      });
  }, []);

  if (checking) {
    return (
      <div className="flex min-h-screen items-center justify-center bg-zinc-50 text-sm text-zinc-600 dark:bg-[#09090b] dark:text-zinc-400">
        Waking up session...
      </div>
    );
  }

  if (!user) {
    if (!showAuth) {
      return <Landing onGetStarted={() => setShowAuth(true)} />;
    }
    return (
      <SignIn
        onSignedIn={(u) => setUser(u)}
        onBackToLanding={() => setShowAuth(false)}
      />
    );
  }

  return (
    <BrowserRouter>
      <Routes>
        <Route
          element={<AppShell user={user} onSignOut={() => setUser(null)} />}
        >
          <Route index element={<Navigate to="/inbox" replace />} />
          <Route
            path="/inbox"
            element={<Inbox user={user} onRefreshUser={refreshUser} />}
          />
          <Route path="/chat" element={<Chat user={user} />} />
          <Route path="/help" element={<Help user={user} />} />

          <Route
            path="/review"
            element={
              <RequireRole user={user} minRole="reviewer">
                <Review user={user} />
              </RequireRole>
            }
          />
          <Route
            path="/review/:recordId"
            element={
              <RequireRole user={user} minRole="reviewer">
                <Review user={user} />
              </RequireRole>
            }
          />
          <Route
            path="/pipeline"
            element={
              <RequireRole user={user} minRole="reviewer">
                <Pipeline />
              </RequireRole>
            }
          />
          <Route
            path="/pipeline/:recordId"
            element={
              <RequireRole user={user} minRole="uploader">
                <Pipeline />
              </RequireRole>
            }
          />
          <Route
            path="/dashboard"
            element={
              <RequireRole user={user} minRole="reviewer">
                <Dashboard />
              </RequireRole>
            }
          />
          <Route
            path="/downloads"
            element={
              <RequireRole user={user} minRole="reviewer">
                <Downloads />
              </RequireRole>
            }
          />
          <Route
            path="/settings"
            element={
              <RequireRole user={user} minRole="admin">
                <Settings user={user} />
              </RequireRole>
            }
          />
          <Route
            path="/audit"
            element={
              <RequireRole user={user} minRole="admin">
                <Audit />
              </RequireRole>
            }
          />
          <Route path="*" element={<Navigate to="/inbox" replace />} />
        </Route>
      </Routes>
    </BrowserRouter>
  );
}

export default App;