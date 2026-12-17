import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";

// P0-2: kopie bazy — codziennie przed porannym cyklem (7 ostatnich) + ręcznie.
export default function Backups() {
  const [data, setData] = useState<Awaited<ReturnType<typeof api.backups>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const load = useCallback(async () => { try { setData(await api.backups()); } catch { /* brak uprawnień */ } }, []);
  useEffect(() => { load(); }, [load]);
  const now = async () => {
    setBusy(true); setMsg({});
    try { const r = await api.backupNow(); setMsg({ ok: `Zapisano ${r.name} (${(r.bytes / 1048576).toFixed(1)} MB)${r.copy ? ` · kopia: ${r.copy}` : ""}` }); await load(); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  if (!data) return null;
  const last = data.backups[0];
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Kopie zapasowe bazy</h2>
      <p className="muted small">Automatycznie co rano przed przeliczeniem, trzymane 7 ostatnich w <code>{data.dir}</code>.
        {data.copy_dir ? <> Dodatkowa kopia: <code>{data.copy_dir}</code>.</> : <> Dodatkową kopię na dysk sieciowy lub OneDrive ustawisz wpisem <code>BACKUP_COPY_DIR=ścieżka</code> w pliku <code>.env</code> w katalogu danych.</>}</p>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      <p className="small">{last ? <>Ostatnia: <b>{new Date(last.created_at).toLocaleString("pl-PL")}</b> · {(last.bytes / 1048576).toFixed(1)} MB · razem {data.backups.length}</> : "Jeszcze nie ma żadnej kopii."}</p>
      <button disabled={busy} onClick={now}>Zrób kopię teraz</button>
    </div>
  );
}
