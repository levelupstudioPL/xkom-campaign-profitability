import { useCallback, useEffect, useState } from "react";
import { api, ApiError } from "../api";

// P1-2: stan produktów w Merchant Center (odrzucone, niedostępne) + ręczne pobranie.
export default function MerchantPanel({ account }: { account: string }) {
  const [st, setSt] = useState<Awaited<ReturnType<typeof api.merchantStatus>> | null>(null);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const load = useCallback(async () => { try { setSt(await api.merchantStatus(account)); } catch { setSt(null); } }, [account]);
  useEffect(() => { load(); }, [load]);
  const sync = async () => {
    setBusy(true); setMsg({});
    try { const r = await api.merchantSync(account); setMsg({ ok: `Pobrano ${r.rows.toLocaleString("pl-PL")} produktów: odrzucone ${r.disapproved}, niedostępne ${r.out_of_stock}. Przelicz listę dnia, żeby zobaczyć karty.` }); await load(); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  if (!st) return null;
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Merchant Center</h2>
      <p className="muted small">Dostępność i odrzucenia produktów z Merchant Center (Merchant API). Zasila karty „Feed”: produkt-lider wydatku niedostępny lub odrzucony, sprzedający produkt odrzucony. Pobierane codziennie razem z danymi Ads.</p>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      {!st.merchant_id ? <p className="small">Wpisz <b>Merchant Center ID</b> w Kalibracji konta (liczba z adresu merchants.google.com).</p>
        : !st.scope_granted ? <div className="warn">Konto Google jest połączone bez uprawnienia do Merchant Center. W „Połączenie z Google” kliknij <b>Rozłącz</b>, a potem <b>Połącz konto Google</b> i zaakceptuj nowe uprawnienie. W Google Cloud włącz też <b>Merchant API</b> (APIs &amp; Services → Library).</div>
        : <p className="small">Konto MC <b>{st.merchant_id}</b>: {st.products.toLocaleString("pl-PL")} produktów, odrzucone <b>{st.disapproved}</b>, niedostępne <b>{st.out_of_stock}</b>{st.fetched_at ? ` · stan z ${new Date(st.fetched_at).toLocaleString("pl-PL")}` : " · jeszcze nie pobrano"}.</p>}
      {st.merchant_id && st.scope_granted && <button disabled={busy} onClick={sync}>Pobierz z Merchant Center</button>}
    </div>
  );
}
