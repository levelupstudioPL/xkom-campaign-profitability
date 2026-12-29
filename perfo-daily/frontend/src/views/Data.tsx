import { useCallback, useEffect, useState } from "react";
import Backups from "./Backups";
import CloudPanel from "./CloudPanel";
import StateDbPanel from "./StateDbPanel";
import Calibration from "./Calibration";
import PricesPanel from "./PricesPanel";
import MailingPanel from "./MailingPanel";
import MerchantPanel from "./MerchantPanel";
import { api, ApiError, type Account, type User } from "../api";
import GooglePanel from "./GooglePanel";

const SOURCE_PL: Record<string, string> = {
  ads_campaign: "Google Ads — kampanie (dzień)", ads_adgroup: "Google Ads — grupy reklam (dzień)",
  ads_search_terms: "Google Ads — wyszukiwane hasła (dzień)", ads_keywords: "Google Ads — słowa kluczowe (dzień)",
  ads_products: "Google Ads — produkty PMax/Shopping (dzień)", ads_asset_groups: "Google Ads — grupy plików PMax (dzień)", ads_changes: "Google Ads — historia zmian", ga4_campaign: "GA4 — kampanie (dzień)",
  ga4_landing: "GA4 — strony docelowe × kampania (dzień)", ga4_device: "GA4 — urządzenia × kampania (dzień)",
};

export default function Data({ account, acc, user, canManage, onChanged }:
  { account: string; acc?: Account; user: User; canManage: boolean; onChanged: () => void }) {
  const [sources, setSources] = useState<{ source: string; required_columns: string[] }[]>([]);
  const [source, setSource] = useState("ads_campaign");
  const [file, setFile] = useState<File | null>(null);
  const [imports, setImports] = useState<any[]>([]);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const [busy, setBusy] = useState(false);
  const [newUser, setNewUser] = useState({ email: "", name: "", password: "", role: "specialist", accounts: "" });
  const [conn, setConn] = useState<{ ads_configured: boolean; ga4_configured: boolean; customer_id?: string | null; ga4_property?: string | null; lookback_days: number } | null>(null);
  const [syncDays, setSyncDays] = useState(30);

  const load = useCallback(async () => {
    try {
      const [s, i] = await Promise.all([api.sources(), api.imports(account)]);
      setSources(s); setImports(i);
      if (canManage) { setConn(await api.connectors(account)); }
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
  }, [account, canManage]);
  useEffect(() => { load(); }, [load]);

  const upload = async () => {
    if (!file) return;
    setBusy(true); setMsg({});
    try {
      const r = await api.uploadCsv(account, source, file);
      setMsg({ ok: `Zaimportowano ${r.rows} wierszy (${r.date_min} – ${r.date_max}). ${r.warnings.join(" ")}` });
      setFile(null); await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd importu" }); }
    finally { setBusy(false); }
  };
  const run = async (dry: boolean) => {
    setBusy(true); setMsg({});
    try {
      const r = await api.runPipeline(account, dry);
      setMsg({ ok: `${dry ? "Dry run" : "Przeliczenie"}: ${r.status}, kandydatów ${r.candidates}, kart ${r.cards}. ${r.log.join(" ")}` + (r.preview ? "\n" + r.preview.map((p: any) => `${p.on_shortlist ? "•" : "  "} ${p.rule_id} ${Math.round(p.value_pln)} zł — ${p.title}`).join("\n") : "") });
      onChanged();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const seed = async () => {
    setBusy(true);
    try { await api.seedDemo(); setMsg({ ok: "Wygenerowano dane demo dla xkom i neonet. Teraz Przelicz." }); await load(); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const checkConn = async () => {
    setBusy(true); setMsg({});
    try { const r = await api.connectorsCheck(account); setMsg({ ok: r.lines.join("\n") }); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const syncNow = async () => {
    setBusy(true); setMsg({ ok: "Pobieram dane z API… (przy 30+ dniach może potrwać kilka minut)" });
    try {
      const r = await api.sync(account, syncDays);
      setMsg({ ok: r.results.map((x: any) => "rows" in x ? `${x.source}: ${x.rows} wierszy (${x.date_min} – ${x.date_max})` : `${x.source}: BŁĄD ${x.error}`).join("\n") });
      await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const createUser = async () => {
    setBusy(true);
    try {
      await api.createUser({ ...newUser, accounts: newUser.accounts.split(",").map((s) => s.trim()).filter(Boolean) });
      setMsg({ ok: `Utworzono ${newUser.email} (hasło tymczasowe — użytkownik zmieni je przy pierwszym logowaniu).` });
      setNewUser({ email: "", name: "", password: "", role: "specialist", accounts: "" });
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const req = sources.find((s) => s.source === source)?.required_columns || [];

  return (
    <div>
      <h1>Dane — {acc?.name}</h1>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok" style={{ whiteSpace: "pre-line" }}>{msg.ok}</div>}

      <div className="panel" style={{ marginBottom: 12 }}>
        <h2>Import CSV z panelu</h2>
        <p className="muted small">Eksport z Google Ads (Raporty → segment „Dzień”) lub GA4 (Eksploracje / raport standardowy → CSV). Nagłówki PL i EN są rozpoznawane automatycznie. Plik z datami D1–Dn zastępuje w bazie te daty dla danego źródła.</p>
        <div className="row">
          <select value={source} onChange={(e) => setSource(e.target.value)} style={{ width: 340 }}>
            {sources.map((s) => <option key={s.source} value={s.source}>{SOURCE_PL[s.source] || s.source}</option>)}
          </select>
          <input type="file" accept=".csv,.tsv,.txt" onChange={(e) => setFile(e.target.files?.[0] || null)} style={{ width: 320 }} />
          <button className="primary" disabled={!file || busy} onClick={upload}>Importuj</button>
        </div>
        <p className="muted small">Wymagane kolumny: {req.join(", ")}</p>
        <div className="row">
          {canManage && <button disabled={busy} onClick={() => run(false)}>Przelicz listę dnia</button>}
          {canManage && <button disabled={busy} onClick={() => run(true)}>Dry run (podgląd kart bez zapisu)</button>}
          {user.role === "admin" && <button className="ghost" disabled={busy} onClick={seed}>Wygeneruj dane demo</button>}
        </div>
      </div>

      {canManage && <GooglePanel user={user} onChanged={load} />}
      {canManage && conn && (
        <div className="panel" style={{ marginBottom: 12 }}>
          <h2>Konektor API (Google Ads + GA4)</h2>
          <p className="muted small">
            Google Ads: <b>{conn.ads_configured ? "skonfigurowany" : "połącz konto Google"}</b>{conn.customer_id ? ` · konto ${conn.customer_id}` : " · wpisz Customer ID w konfiguracji konta poniżej"} &nbsp;|&nbsp;
            GA4: <b>{conn.ga4_configured ? "skonfigurowany" : "połącz konto Google powyżej"}</b>{conn.ga4_property ? ` · usługa ${conn.ga4_property}` : " · wpisz GA4 property ID poniżej"}
          </p>
          <div className="row">
            <button disabled={busy} onClick={checkConn}>Sprawdź połączenia</button>
            <select value={syncDays} onChange={(e) => setSyncDays(Number(e.target.value))} style={{ width: 150 }}>
              {[3, 7, 14, 30, 60, 90].map((d) => <option key={d} value={d}>ostatnie {d} dni</option>)}
            </select>
            <button className="primary" disabled={busy || !(conn.ads_configured || conn.ga4_configured)} onClick={syncNow}>Pobierz z API</button>
            <span className="muted small">Codziennie o 7:00 serwer robi kopię bazy, pobiera ostatnie {conn.lookback_days} dni i przelicza listę. Pierwszy raz pobierz 90 dni.</span>
          </div>
        </div>
      )}

      <div className="panel" style={{ marginBottom: 12 }}>
        <h2>Ostatnie importy</h2>
        {imports.length === 0 ? <p className="muted">Brak importów.</p> : (
          <table><thead><tr><th>Kiedy</th><th>Źródło</th><th>Plik</th><th>Wiersze</th><th>Zakres dat</th><th>Uwagi</th></tr></thead>
            <tbody>{imports.slice(0, 30).map((b) => (
              <tr key={b.id}><td>{new Date(b.imported_at).toLocaleString("pl-PL")}</td><td>{b.source}</td><td>{b.filename}</td><td>{b.rows}</td><td>{b.date_min} – {b.date_max}</td><td className="muted small">{(b.warnings || []).join("; ")}</td></tr>
            ))}</tbody></table>
        )}
      </div>

      {canManage && <Calibration account={account} onChanged={onChanged} />}
      {canManage && <MerchantPanel account={account} />}
      {canManage && <PricesPanel account={account} isAdmin={user.role === "admin"} />}
      {user.role === "admin" && <MailingPanel accounts={user.accounts?.length ? user.accounts : ["xkom", "neonet"]} />}
      {user.role === "admin" && <CloudPanel />}
      {user.role === "admin" && <StateDbPanel />}
      {user.role === "admin" && <Backups />}

      {user.role === "admin" && (
        <div className="panel">
          <h2>Nowy użytkownik</h2>
          <div className="row">
            <div className="field" style={{ width: 220 }}><label>E-mail</label><input value={newUser.email} onChange={(e) => setNewUser({ ...newUser, email: e.target.value })} /></div>
            <div className="field" style={{ width: 180 }}><label>Imię i nazwisko</label><input value={newUser.name} onChange={(e) => setNewUser({ ...newUser, name: e.target.value })} /></div>
            <div className="field" style={{ width: 180 }}><label>Hasło tymczasowe</label><input type="password" value={newUser.password} onChange={(e) => setNewUser({ ...newUser, password: e.target.value })} /></div>
            <div className="field" style={{ width: 140 }}><label>Rola</label><select value={newUser.role} onChange={(e) => setNewUser({ ...newUser, role: e.target.value })}><option value="specialist">specialist</option><option value="lead">lead</option><option value="admin">admin</option></select></div>
            <div className="field" style={{ width: 160 }}><label>Konta (puste = wszystkie)</label><input value={newUser.accounts} onChange={(e) => setNewUser({ ...newUser, accounts: e.target.value })} placeholder="xkom, neonet" /></div>
          </div>
          <button className="primary" disabled={busy || !newUser.email || !newUser.password} onClick={createUser}>Utwórz</button>
        </div>
      )}
    </div>
  );
}
