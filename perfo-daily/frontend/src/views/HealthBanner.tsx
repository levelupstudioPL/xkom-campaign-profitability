import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Health, type User } from "../api";

// P0-5 alert o nieudanym porannym cyklu + P0-3 ostrzeżenie o danych demo. Odświeżane co 10 min.
export default function HealthBanner({ user, account, onChanged }: { user: User; account: string; onChanged: () => void }) {
  const [h, setH] = useState<Health | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<string | null>(null);
  const [open, setOpen] = useState(false);
  const manager = user.role === "lead" || user.role === "admin";

  const load = useCallback(async () => {
    try {
      const r = await api.health();
      setH(r);
      // powiadomienie systemowe w aplikacji desktopowej — raz na cykl
      if (manager && r.alert && window.perfoDesktop?.notify) {
        const key = `perfo.alerted.${r.cycle_id || r.last_ok_at || "none"}`;
        try {
          if (!localStorage.getItem(key)) {
            window.perfoDesktop.notify("Perfo Daily — uwaga", r.reason || "Problem z porannym cyklem");
            localStorage.setItem(key, "1");
          }
        } catch { /* brak localStorage */ }
      }
    } catch { /* serwer niedostępny — obsługuje to reszta aplikacji */ }
  }, [manager]);
  useEffect(() => { load(); const t = setInterval(load, 10 * 60 * 1000); return () => clearInterval(t); }, [load]);

  const removeDemo = async () => {
    if (!window.confirm(`Usunąć dane demo z konta ${account}? Zostaną usunięte wygenerowane wiersze i karty policzone na nich; prawdziwe importy zostają. Lista przeliczy się od nowa.`)) return;
    setBusy(true); setMsg(null);
    try {
      const r = await api.removeDemo(account);
      const rows = Object.entries(r.removed).filter(([k]) => k !== "cards").reduce((a, [, v]) => a + v, 0);
      setMsg(`Usunięto ${rows.toLocaleString("pl-PL")} wierszy demo i ${r.removed.cards ?? 0} kart.${r.recalculated ? ` Nowa lista: ${r.recalculated.cards} kart.` : " Pobierz dane z API, żeby policzyć listę."}`);
      await load(); onChanged();
    } catch (e) { setMsg(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setBusy(false); }
  };

  if (!h) return null;
  const demoHere = h.demo_accounts.includes(account);
  return (
    <>
      {manager && h.alert && (
        <div className={h.alert === "error" ? "error banner" : "warn banner"}>
          <b>{h.reason}</b>
          {h.last && <span className="muted small"> · ostatni cykl {new Date(h.last.started_at).toLocaleString("pl-PL")} ({h.last.status})</span>}
          {h.last?.problems?.length ? <> · <button className="link" onClick={() => setOpen(!open)}>{open ? "ukryj" : `szczegóły (${h.last.problems.length})`}</button></> : null}
          {open && <ul className="small">{h.last!.problems.map((p, i) => <li key={i}>{p}</li>)}</ul>}
        </div>
      )}
      {demoHere && (
        <div className="warn banner">
          <b>To konto zawiera dane demo.</b> Karty mogą być policzone na wymyślonych liczbach — nie traktuj ich jako prawdziwych.
          {manager && <> <button disabled={busy} onClick={removeDemo}>Usuń dane demo</button></>}
        </div>
      )}
      {msg && <div className="ok banner">{msg}</div>}
    </>
  );
}
