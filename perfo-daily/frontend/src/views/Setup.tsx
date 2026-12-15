import { useState } from "react";
import { api, ApiError, type User } from "../api";

export default function Setup({ installed, onDone }: { installed: boolean; onDone: (u: User) => void }) {
  const [email, setEmail] = useState("");
  const [name, setName] = useState("");
  const [password, setPassword] = useState("");
  const [again, setAgain] = useState("");
  const [demo, setDemo] = useState(true);
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (password !== again) { setError("Hasła się różnią"); return; }
    setBusy(true); setError(null);
    try { onDone(await api.setupAdmin({ email: email.trim(), name: name.trim(), password, demo_data: demo })); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Błąd połączenia z serwerem"); }
    finally { setBusy(false); }
  };

  return (
    <div className="login panel" style={{ maxWidth: 440 }}>
      <h1>Witaj w Perfo Daily</h1>
      <p className="muted">{installed ? "Serwer działa na tym komputerze." : "Pierwsze uruchomienie."} Załóż konto administratora — będziesz nim logować się do aplikacji i dodawać kolejne osoby.</p>
      <form onSubmit={submit}>
        <div className="field"><label>Imię i nazwisko</label><input value={name} onChange={(e) => setName(e.target.value)} required autoFocus /></div>
        <div className="field"><label>E-mail (login)</label><input type="email" value={email} onChange={(e) => setEmail(e.target.value)} required /></div>
        <div className="field"><label>Hasło (min. 12 znaków, mała i wielka litera, cyfra)</label><input type="password" value={password} onChange={(e) => setPassword(e.target.value)} required minLength={12} /></div>
        <div className="field"><label>Powtórz hasło</label><input type="password" value={again} onChange={(e) => setAgain(e.target.value)} required /></div>
        <div className="field"><label><input type="checkbox" checked={demo} onChange={(e) => setDemo(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />Wgraj dane demo (60 dni, konta x-kom i Neonet), żeby od razu zobaczyć działające karty</label></div>
        {error && <div className="error">{error}</div>}
        <button className="primary" type="submit" disabled={busy} style={{ width: "100%" }}>{busy ? "Konfiguruję…" : "Utwórz konto i uruchom"}</button>
      </form>
    </div>
  );
}
