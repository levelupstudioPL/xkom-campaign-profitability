import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";

// P1-4: ceny konkurencji z monitoringu cen — ustawienia (admin), stan, ręczne pobranie.
export default function PricesPanel({ account, isAdmin }: { account: string; isAdmin: boolean }) {
  const [st, setSt] = useState<Awaited<ReturnType<typeof api.pricesStatus>> | null>(null);
  const [form, setForm] = useState({ price_monitor_url: "", price_monitor_user: "", price_monitor_password: "", price_monitor_accounts: "" });
  const [saved, setSaved] = useState<Record<string, string>>({});
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});

  const load = useCallback(async () => {
    try { setSt(await api.pricesStatus(account)); } catch { setSt(null); }
    if (isAdmin) {
      try {
        const g = await api.googleStatus();
        const s = g.settings as Record<string, string>;
        setSaved(s);
        setForm({ price_monitor_url: s.price_monitor_url || "", price_monitor_user: s.price_monitor_user || "", price_monitor_password: "", price_monitor_accounts: s.price_monitor_accounts || "" });
      } catch { /* brak uprawnień */ }
    }
  }, [account, isAdmin]);
  useEffect(() => { load(); }, [load]);

  const save = async () => {
    setBusy(true); setMsg({});
    try {
      const body: Record<string, string> = { ...form };
      if (!body.price_monitor_password) delete body.price_monitor_password;
      await api.googleSettings(body); await load(); setMsg({ ok: "Zapisano ustawienia monitoringu cen." });
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const sync = async () => {
    setBusy(true); setMsg({});
    try {
      const r = await api.pricesSync(account);
      setMsg({ ok: `Pobrano ceny ${r.rows.toLocaleString("pl-PL")} produktów (dane z ${r.generated_at ? new Date(r.generated_at).toLocaleString("pl-PL") : "—"})${r.stale ? " — UWAGA: dane monitoringu są przeterminowane" : ""}. Kliknij „Przelicz listę dnia”, żeby zobaczyć karty cenowe.` });
      await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };

  if (!st) return null;
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Ceny konkurencji</h2>
      <p className="muted small">Z monitoringu cen x-komu (dopasowanie po SKU = ID produktu w Ads). Karta „Cena” pojawia się, gdy produkt jest nierentowny w kampanii, a x-kom jest drożej od najtańszej konkurencji o ponad 5%. Codziennie pobierane razem z danymi Ads, tylko gdy monitoring wystawił nowe ceny.</p>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      <p className="small">
        {!st.configured ? "Nie skonfigurowano — wpisz login i hasło do dashboardu monitoringu cen." :
          !st.enabled_for_account ? `To konto nie jest objęte monitoringiem (konta: ${saved.price_monitor_accounts || "—"}).` :
          <>W bazie: <b>{st.products.toLocaleString("pl-PL")}</b> produktów z porównaniem, w tym <b>{st.pricier_than_5pct.toLocaleString("pl-PL")}</b> droższych od konkurencji o &gt;5%{st.generated_at ? <> · dane z {new Date(st.generated_at).toLocaleString("pl-PL")}</> : null}.</>}
      </p>
      {st.configured && st.enabled_for_account && <button disabled={busy} onClick={sync}>Pobierz ceny teraz</button>}
      {isAdmin && (
        <details style={{ marginTop: 10 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Ustawienia monitoringu cen (admin)</summary>
          <div className="row" style={{ marginTop: 8 }}>
            <div className="field" style={{ width: 320 }}><label>Adres</label><input value={form.price_monitor_url} onChange={(e) => setForm({ ...form, price_monitor_url: e.target.value })} /></div>
            <div className="field" style={{ width: 160 }}><label>Login</label><input value={form.price_monitor_user} onChange={(e) => setForm({ ...form, price_monitor_user: e.target.value })} /></div>
            <div className="field" style={{ width: 220 }}><label>Hasło {saved.price_monitor_password ? `(zapisane ${saved.price_monitor_password})` : ""}</label><input type="password" value={form.price_monitor_password} onChange={(e) => setForm({ ...form, price_monitor_password: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
            <div className="field" style={{ width: 140 }}><label>Konta (po przecinku)</label><input value={form.price_monitor_accounts} onChange={(e) => setForm({ ...form, price_monitor_accounts: e.target.value })} placeholder="xkom" /></div>
          </div>
          <button className="primary" disabled={busy} onClick={save}>Zapisz</button>
        </details>
      )}
    </div>
  );
}
