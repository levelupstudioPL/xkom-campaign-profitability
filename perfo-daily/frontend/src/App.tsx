import { useCallback, useEffect, useState } from "react";
import { api, ApiError, setCsrf, type Account, type User } from "./api";
import Login from "./views/Login";
import Today from "./views/Today";
import History from "./views/History";
import Rules from "./views/Rules";
import Data from "./views/Data";
import Status from "./views/Status";
import Feedback from "./views/Feedback";
import Setup from "./views/Setup";
import Reset from "./views/Reset";
import UpdateBanner from "./views/UpdateBanner";
import HealthBanner from "./views/HealthBanner";
import ChangePassword from "./views/ChangePassword";

type View = "today" | "status" | "history" | "rules" | "data" | "feedback";

declare global {
  interface Window {
    perfoDesktop?: {
      version: string; notify: (title: string, body: string) => void; changeServer: () => void;
      openExternal: (url: string) => void; setBadge: (n: number) => void; getConfig: () => Promise<{ serverUrl: string; version: string }>;
    };
  }
}

export default function App() {
  const [user, setUser] = useState<User | null | undefined>(undefined);
  const [setup, setSetup] = useState<{ needs_setup: boolean; installed: boolean } | null>(null);
  const [serverVersion, setServerVersion] = useState<string>("");
  useEffect(() => { api.setupStatus().then((s) => setServerVersion(s.version)).catch(() => { /* brak serwera */ }); }, []);
  const [accounts, setAccounts] = useState<Account[]>([]);
  const [rev, setRev] = useState(0);
  const [account, setAccount] = useState<string>(() => localStorage.getItem("perfo.account") || "");
  const [view, setView] = useState<View>("today");
  const [claude, setClaude] = useState(false);
  const [newFeedback, setNewFeedback] = useState(0);
  const refreshFeedback = useCallback(() => { api.feedbackCount().then((r) => setNewFeedback(r.new)).catch(() => setNewFeedback(0)); }, []);
  const signedIn = !!user && !user.must_change_password;
  useEffect(() => { if (signedIn) refreshFeedback(); }, [signedIn, refreshFeedback]);

  const loadAccounts = useCallback(async () => {
    api.googleStatus().then((g) => setClaude(!!g.claude_configured)).catch(() => setClaude(false));
    const accs = await api.accounts();
    setAccounts(accs);
    setAccount((a) => (a && accs.some((x) => x.key === a) ? a : accs[0]?.key || ""));
  }, []);

  useEffect(() => {
    api.me().then((u) => { setCsrf(u.csrf_token); setUser(u); loadAccounts(); })
      .catch(async () => {
        try { const st = await api.setupStatus(); setSetup(st); } catch { /* brak serwera */ }
        setUser(null);
      });
  }, [loadAccounts]);

  useEffect(() => { if (account) localStorage.setItem("perfo.account", account); }, [account]);

  const onLogin = (u: User) => { setCsrf(u.csrf_token); setUser(u); loadAccounts(); };
  const onLogout = async () => {
    try { await api.logout(); } catch (e) { if (!(e instanceof ApiError && e.status === 401)) throw e; }
    setCsrf(null); setUser(null);
  };

  const resetToken = new URLSearchParams(window.location.search).get("reset");
  if (resetToken) return <Reset token={resetToken} onDone={(u) => { onLogin(u); }} />;
  if (user === undefined) return <div className="empty">Ładowanie…</div>;
  if (user === null && setup?.needs_setup) return <Setup installed={setup.installed} onDone={(u) => { setSetup(null); onLogin(u); }} />;
  if (user === null) return <Login onLogin={onLogin} />;
  if (user.must_change_password) return <ChangePassword user={user} onDone={(u) => { setCsrf(u.csrf_token); setUser(u); }} />;

  const acc = accounts.find((a) => a.key === account);
  const canManage = user.role === "lead" || user.role === "admin";

  return (
    <div className="app">
      <header className="topbar">
        <span className="brand">Perfo Daily</span>
        {serverVersion && (
          <span className="version muted small" title={window.perfoDesktop ? `Serwer ${serverVersion} · aplikacja desktopowa ${window.perfoDesktop.version}` : `Serwer ${serverVersion}`}>
            v{serverVersion}{window.perfoDesktop && window.perfoDesktop.version !== serverVersion ? ` · aplikacja ${window.perfoDesktop.version}` : ""}
          </span>
        )}
        <select value={account} onChange={(e) => setAccount(e.target.value)} style={{ width: 160 }}>
          {accounts.map((a) => <option key={a.key} value={a.key}>{a.name}</option>)}
        </select>
        <nav>
          <button className={view === "today" ? "active" : ""} onClick={() => setView("today")}>Dziś</button>
          <button className={view === "status" ? "active" : ""} onClick={() => setView("status")}>Status</button>
          <button className={view === "history" ? "active" : ""} onClick={() => setView("history")}>Historia</button>
          <button className={view === "rules" ? "active" : ""} onClick={() => setView("rules")}>Reguły</button>
          <button className={view === "data" ? "active" : ""} onClick={() => setView("data")}>Dane</button>
          <button className={view === "feedback" ? "active" : ""} onClick={() => setView("feedback")}>Feedback{newFeedback > 0 && <span className="count" aria-label={`nowe zgłoszenia: ${newFeedback}`}>{newFeedback}</span>}</button>
        </nav>
        <span className="spacer" />
        <span className="muted small">{user.name} · {user.role}</span>
        {window.perfoDesktop && <button className="ghost small" onClick={() => window.perfoDesktop!.changeServer()}>Serwer</button>}
        <button className="ghost" onClick={onLogout}>Wyloguj</button>
      </header>
      <main className="main">
        <UpdateBanner user={user} />
        {account && <HealthBanner user={user} account={account} onChanged={() => { loadAccounts(); setRev((r) => r + 1); }} />}
        {!account && <div className="empty">Brak dostępu do żadnego konta — poproś administratora.</div>}
        {account && view === "today" && <Today key={rev} account={account} acc={acc} user={user} canManage={canManage} claude={claude} />}
        {view === "status" && <Status />}
        {view === "feedback" && <Feedback account={account} accounts={accounts} onChanged={refreshFeedback} />}
        {account && view === "history" && <History account={account} user={user} claude={claude} />}
        {account && view === "rules" && <Rules account={account} canManage={canManage} />}
        {account && view === "data" && <Data account={account} acc={acc} user={user} canManage={canManage} onChanged={loadAccounts} />}
      </main>
    </div>
  );
}
