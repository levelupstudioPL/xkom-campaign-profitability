import { useState } from "react";
import { api, ApiError, type User } from "../api";

export default function Login({ onLogin }: { onLogin: (u: User) => void }) {
  const [email, setEmail] = useState("");
  const [password, setPassword] = useState("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const forgot = async () => {
    setError(null);
    try {
      const { reset_url } = await api.resetRequest();
      window.location.href = reset_url;
    } catch (err) {
      setError(err instanceof ApiError && err.status === 403
        ? "Hasło można zresetować tylko na komputerze, na którym działa serwer Perfo Daily. Poproś administratora o reset."
        : err instanceof ApiError ? err.message : "Nie udało się połączyć z serwerem");
    }
  };

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    setBusy(true); setError(null);
    try {
      onLogin(await api.login(email.trim(), password));
    } catch (err) {
      setError(err instanceof ApiError ? err.message : "Nie udało się połączyć z serwerem");
    } finally { setBusy(false); }
  };

  return (
    <div className="login panel">
      <h1>Perfo Daily</h1>
      <p className="muted">Codzienna shortlista poprawek kampanii x-kom / Neonet</p>
      <form onSubmit={submit}>
        <div className="field"><label>E-mail</label><input type="email" autoComplete="username" value={email} onChange={(e) => setEmail(e.target.value)} required autoFocus /></div>
        <div className="field"><label>Hasło</label><input type="password" autoComplete="current-password" value={password} onChange={(e) => setPassword(e.target.value)} required /></div>
        {error && <div className="error">{error}</div>}
        <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>{busy ? "Logowanie…" : "Zaloguj"}</button>
      </form>
      <p className="small muted" style={{ marginTop: 12 }}><a href="#" onClick={(e) => { e.preventDefault(); forgot(); }}>Nie pamiętasz hasła? Ustaw nowe</a></p>
      {window.perfoDesktop && <p className="small muted" style={{ marginTop: 12 }}><a href="#" onClick={(e) => { e.preventDefault(); window.perfoDesktop!.changeServer(); }}>Zmień adres serwera</a></p>}
    </div>
  );
}
