import { useEffect, useState } from "react";
import { api, ApiError, type User } from "../api";

export default function Reset({ token, onDone }: { token: string; onDone: (u: User) => void }) {
  const [users, setUsers] = useState<{ email: string; name: string; role: string }[]>([]);
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  useEffect(() => {
    api.resetInfo(token).then((r) => { setUsers(r.users); setEmail(r.users.find((u) => u.role === "admin")?.email || r.users[0]?.email || ""); })
      .catch((e) => setError(e instanceof ApiError ? e.message : "Błąd"));
  }, [token]);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== again) { setError("Hasła się różnią"); return; }
    setBusy(true); setError(null);
    try { const u = await api.resetPassword({ token, email, new_password: password }); window.history.replaceState({}, "", "/"); onDone(u); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Błąd"); }
    finally { setBusy(false); }
  };

  return (
    <div className="login panel" style={{ maxWidth: 440 }}>
      <h1>Nowe hasło administratora</h1>
      <p className="muted">Ten ekran otwiera się tylko z komputera, na którym działa serwer, z jednorazowego linku ważnego 30 minut. Wybierz konto i ustaw nowe hasło — stare sesje zostaną wylogowane.</p>
      {error && <div className="error">{error}</div>}
      {users.length > 0 && (
        <form onSubmit={submit}>
          <div className="field"><label>Konto</label>
            <select value={email} onChange={(e) => setEmail(e.target.value)}>{users.map((u) => <option key={u.email} value={u.email}>{u.email} — {u.name} ({u.role})</option>)}</select></div>
          <div className="field"><label>Nowe hasło (min. 12 znaków, mała i wielka litera, cyfra)</label><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={12} autoFocus /></div>
          <div className="field"><label>Powtórz hasło</label><input type="password" value={again} onChange={(e) => setAgain(e.target.value)} required /></div>
          <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>{busy ? "Zapisuję…" : "Ustaw hasło i zaloguj"}</button>
        </form>
      )}
    </div>
  );
}
