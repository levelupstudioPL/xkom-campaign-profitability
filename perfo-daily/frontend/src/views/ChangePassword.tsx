import { useState } from "react";
import { api, ApiError, type User } from "../api";

export default function ChangePassword({ user, onDone }: { user: User; onDone: (u: User) => void }) {
  const [current, setCurrent] = useState("");
  const [next, setNext] = useState("");
  const [again, setAgain] = useState("");
  const [error, setError] = useState<string | null>(null);

  const submit = async (e: React.FormEvent) => {
    e.preventDefault();
    if (next !== again) { setError("Nowe hasła się różnią"); return; }
    try { onDone(await api.changePassword(current, next)); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Błąd"); }
  };
  return (
    <div className="login panel">
      <h1>Ustaw nowe hasło</h1>
      <p className="muted">Cześć {user.name}. Przy pierwszym logowaniu musisz zmienić hasło tymczasowe (min. 12 znaków, mała i wielka litera, cyfra).</p>
      <form onSubmit={submit}>
        <div className="field"><label>Obecne hasło</label><input type="password" value={current} onChange={(e) => setCurrent(e.target.value)} required /></div>
        <div className="field"><label>Nowe hasło</label><input type="password" value={next} onChange={(e) => setNext(e.target.value)} required minLength={12} /></div>
        <div className="field"><label>Powtórz nowe hasło</label><input type="password" value={again} onChange={(e) => setAgain(e.target.value)} required /></div>
        {error && <div className="error">{error}</div>}
        <button className="primary" type="submit" style={{ width: "100%" }}>Zapisz</button>
      </form>
    </div>
  );
}
