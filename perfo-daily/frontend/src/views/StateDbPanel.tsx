import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type StateDb } from "../api";

// Etap 2 chmury: wspólna baza stanu (Neon) — listy z chmury i „Zrobione” z aplikacji w jednym miejscu.
export default function StateDbPanel() {
  const [st, setSt] = useState<StateDb | null>(null);
  const [url, setUrl] = useState("");
  const [edit, setEdit] = useState(false);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const load = useCallback(async () => { try { setSt(await api.stateDb()); } catch { /* brak uprawnień */ } }, []);
  useEffect(() => { load(); }, [load]);

  const connect = async () => {
    setBusy(true); setMsg({});
    try {
      const r = await api.stateDbConnect(url.trim());
      setUrl(""); setEdit(false);
      const base = r.used_existing ? "Podłączono. Baza miała już dane, więc aplikacja korzysta z nich."
        : `Podłączono i skopiowano: użytkownicy ${r.copied.users ?? 0}, karty ${r.copied.cards ?? 0}.`;
      if (r.cloud && r.cloud !== "ok") setMsg({ ok: base, err: `Adres nie trafił do chmury: ${r.cloud}. Kliknij „Zaktualizuj ustawienia w chmurze”.` });
      else setMsg({ ok: base + (r.cloud === "ok" ? " Chmura dostała adres i od następnego cyklu zapisuje tu listy." : "") });
      await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  if (!st) return null;
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Wspólna baza (Neon)</h2>
      <p className="muted small">Łączy poranny cykl w chmurze z aplikacją: listy, „Zrobione”, notatki, użytkownicy i kalibracja są w jednej bazie Postgres.
        Surowe dane Ads i GA4 zostają poza nią.</p>
      {st.configured && <p className="small">{st.ok ? <>Połączono z <code>{st.host}</code> · {st.size_mb} MB</> : <span className="error">Brak połączenia z {st.host}: {st.error}</span>}</p>}
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      {(!st.configured || edit) ? (
        <>
          <p className="small">W Neon otwórz projekt, kliknij <b>Connect</b>, pokaż hasło i skopiuj cały <b>Connection string</b> (zaczyna się od <code>postgresql://</code>).</p>
          <div className="field"><label>Adres bazy</label>
            <input type="password" autoComplete="off" value={url} onChange={(e) => setUrl(e.target.value)} placeholder="postgresql://…" /></div>
          <button className="primary" disabled={busy || !url.trim()} onClick={connect}>{busy ? "Łączę i kopiuję…" : "Podłącz bazę"}</button>
        </>
      ) : <button className="ghost small" onClick={() => setEdit(true)}>Zmień bazę</button>}
    </div>
  );
}
