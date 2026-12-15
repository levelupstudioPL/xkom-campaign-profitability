import { useEffect, useState } from "react";
import { api, ApiError, type User } from "../api";

type Info = Awaited<ReturnType<typeof api.updateCheck>>;

export default function UpdateBanner({ user }: { user: User }) {
  const [info, setInfo] = useState<Info | null>(null);
  const [msg, setMsg] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);
  const [hidden, setHidden] = useState(false);

  useEffect(() => {
    let timer: number | undefined;
    const load = () => api.updateCheck().then(setInfo).catch(() => setInfo(null));
    load();
    timer = window.setInterval(load, 6 * 60 * 60 * 1000);
    return () => clearInterval(timer);
  }, []);
  useEffect(() => {
    if (!info?.state || !["downloading", "installing"].includes(info.state.status)) return;
    const t = setInterval(() => api.updateCheck().then(setInfo).catch(() => { /* serwer restartuje */ }), 3000);
    return () => clearInterval(t);
  }, [info?.state?.status]);

  if (!info || !info.available || hidden) return null;
  const apply = async () => {
    setBusy(true); setMsg(null);
    try { const r = await api.updateApply(); setInfo({ ...info, state: r.state }); }
    catch (e) { setMsg(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setBusy(false); }
  };
  const st = info.state?.status;
  return (
    <div className="ok" style={{ margin: "0 0 12px", display: "flex", gap: 12, alignItems: "center", flexWrap: "wrap" }}>
      <span>Dostępna nowa wersja Perfo Daily <b>{info.latest}</b> (masz {info.current}).</span>
      {user.role === "admin" && info.can_apply && !st?.match(/downloading|installing/) && (
        <button className="primary small" disabled={busy} onClick={apply}>{info.platform === "win32" ? "Aktualizuj serwer teraz" : "Pobierz aktualizację"}</button>
      )}
      {st === "downloading" && <span className="small">Pobieram {info.state?.detail}…</span>}
      {st === "installing" && <span className="small">Instaluję — serwer uruchomi się ponownie za chwilę, odśwież stronę za ~1 min.</span>}
      {st === "error" && <span className="small" style={{ color: "var(--critical)" }}>Błąd: {info.state?.detail}</span>}
      {st === "idle" && info.state?.detail && <span className="small">{info.state.detail}</span>}
      <a href={info.page} target="_blank" rel="noopener" className="small">co nowego</a>
      {msg && <span className="small" style={{ color: "var(--critical)" }}>{msg}</span>}
      <button className="ghost small" onClick={() => setHidden(true)}>×</button>
    </div>
  );
}
