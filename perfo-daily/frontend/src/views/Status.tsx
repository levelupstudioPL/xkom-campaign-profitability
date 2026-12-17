import { useCallback, useEffect, useState } from "react";
import { api, ApiError, pln } from "../api";

type Fresh = { date_max: string | null; age_days: number | null; level: "ok" | "warn" | "bad" | "none" };
type AccStatus = {
  account: string; name: string; level: "ok" | "warn" | "bad";
  data: { ads: Fresh; ga4: Fresh; imports: Record<string, { date_max: string; imported_at: string; rows: number; filename: string } | null> };
  run: { date: string; status: string; started_at: string; finished_at?: string; candidates: number; cards: number; log: string[] } | null;
  list: { run_date: string | null; shortlist: number; handled: number; open_critical: number; open: number; done: number; snoozed: number; dismissed: number; value_open: number; value_done: number };
  team: { name: string; done: number; snoozed: number; dismissed: number; value_done: number; last_at: string | null }[];
  verification: { improved: number; no_change: number; worse?: number; no_data: number; recovered_pln_per_day: number; pending: number };
  flagged_rules: { rule_id: string; name: string; dismiss_rate: number }[];
};

const LEVEL: Record<string, { label: string; cls: string }> = {
  ok: { label: "OK", cls: "good" }, warn: { label: "Uwaga", cls: "medium" }, bad: { label: "Problem", cls: "critical" }, none: { label: "Brak danych", cls: "critical" },
};
const SRC: Record<string, string> = {
  ads_campaign: "Ads kampanie", ads_adgroup: "Ads grupy", ads_search_terms: "Ads hasła", ads_keywords: "Ads słowa",
  ads_products: "Ads produkty", ads_asset_groups: "Ads PMax grupy", ads_changes: "Ads historia zmian", ga4_campaign: "GA4 kampanie", ga4_landing: "GA4 landing", ga4_device: "GA4 urządzenia",
};

export default function Status() {
  const [data, setData] = useState<AccStatus[]>([]);
  const [generated, setGenerated] = useState<string>("");
  const [days, setDays] = useState(7);
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.status(days) as { generated_at: string; accounts: AccStatus[] };
      setData(r.accounts); setGenerated(r.generated_at); setError(null);
    } catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
  }, [days]);
  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = setInterval(load, 2 * 60 * 1000); return () => clearInterval(t); }, [load]);

  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <div><h1>Status</h1><span className="muted small">Stan danych, przeliczeń i obsługi list — wszystkie konta · odświeżono {generated ? new Date(generated).toLocaleTimeString("pl-PL") : "—"}</span></div>
        <div className="row">
          <select value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 150 }}>
            {[1, 7, 14, 30].map((d) => <option key={d} value={d}>zespół: {d} {d === 1 ? "dzień" : "dni"}</option>)}
          </select>
          <button className="ghost" onClick={load}>Odśwież</button>
        </div>
      </div>
      {error && <div className="error">{error}</div>}
      {data.map((a) => <AccountPanel key={a.account} a={a} />)}
      {data.length === 0 && !error && <div className="empty panel">Brak kont.</div>}
    </div>
  );
}

function Chip({ level, text }: { level: string; text: string }) {
  const l = LEVEL[level] || LEVEL.none;
  return <span className={`badge ${l.cls}`} style={{ textTransform: "none" }}>{text || l.label}</span>;
}

function AccountPanel({ a }: { a: AccStatus }) {
  const progress = a.list.shortlist ? Math.round((a.list.handled / a.list.shortlist) * 100) : 0;
  const runLevel = !a.run ? "none" : a.run.status === "ok" ? "ok" : a.run.status === "blocked" ? "bad" : "warn";
  const listLevel = a.list.open_critical > 0 ? "bad" : a.list.shortlist && progress < 50 ? "warn" : "ok";
  return (
    <div className="panel" style={{ marginBottom: 14, borderLeft: `4px solid var(--${a.level === "ok" ? "good" : a.level === "warn" ? "medium" : "critical"})` }}>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 10 }}>
        <h2 style={{ margin: 0 }}>{a.name} <Chip level={a.level} text="" /></h2>
        <span className="muted small">lista za {a.list.run_date || "—"}</span>
      </div>

      <div className="grid-kpi">
        <div className="kpi">
          <div className="row" style={{ justifyContent: "space-between" }}><span className="l">Dane Google Ads</span><Chip level={a.data.ads.level} text={a.data.ads.age_days == null ? "brak" : `${a.data.ads.age_days} dni`} /></div>
          <div className="v" style={{ fontSize: 15 }}>{a.data.ads.date_max || "—"}</div>
        </div>
        <div className="kpi">
          <div className="row" style={{ justifyContent: "space-between" }}><span className="l">Dane GA4</span><Chip level={a.data.ga4.level} text={a.data.ga4.age_days == null ? "brak" : `${a.data.ga4.age_days} dni`} /></div>
          <div className="v" style={{ fontSize: 15 }}>{a.data.ga4.date_max || "—"}</div>
        </div>
        <div className="kpi">
          <div className="row" style={{ justifyContent: "space-between" }}><span className="l">Przeliczenie</span><Chip level={runLevel} text={a.run ? a.run.status : "brak"} /></div>
          <div className="v" style={{ fontSize: 15 }}>{a.run ? `${a.run.cards} kart z ${a.run.candidates} sygnałów` : "—"}</div>
          <div className="muted small">{a.run?.finished_at ? new Date(a.run.finished_at).toLocaleString("pl-PL") : ""}</div>
        </div>
        <div className="kpi">
          <div className="row" style={{ justifyContent: "space-between" }}><span className="l">Obsługa listy dnia</span><Chip level={listLevel} text={`${a.list.handled}/${a.list.shortlist}`} /></div>
          <div style={{ height: 8, background: "#e5e7eb", borderRadius: 4, margin: "8px 0 4px" }}><div style={{ width: `${progress}%`, height: "100%", background: "var(--good)", borderRadius: 4 }} /></div>
          <div className="muted small">{a.list.done} zrobione · {a.list.snoozed} odłożone · {a.list.dismissed} odrzucone · {a.list.open} otwarte{a.list.open_critical ? ` (${a.list.open_critical} kryt.)` : ""}</div>
        </div>
        <div className="kpi">
          <span className="l">Wartość: otwarte / zrobione</span>
          <div className="v" style={{ fontSize: 15 }}>{pln(a.list.value_open)} / <span style={{ color: "var(--good)" }}>{pln(a.list.value_done)}</span></div>
          <div className="muted small">zł/dzień w grze</div>
        </div>
        <div className="kpi">
          <span className="l">Weryfikacje 30 dni</span>
          <div className="v" style={{ fontSize: 15 }}><span style={{ color: "var(--good)" }}>{a.verification.improved} ✓</span> · {a.verification.no_change} bez zmian{a.verification.worse ? <> · <span style={{ color: "var(--critical)" }}>{a.verification.worse} gorzej</span></> : null} · {a.verification.no_data} b/d</div>
          <div className="muted small">odzyskano {pln(a.verification.recovered_pln_per_day)}/dzień · {a.verification.pending} czeka</div>
        </div>
      </div>

      {a.run && a.run.log.length > 0 && a.run.status !== "ok" && <div className="error">{a.run.log.join(" ")}</div>}

      <div className="row" style={{ alignItems: "flex-start", gap: 20 }}>
        <div style={{ flex: 1, minWidth: 320 }}>
          <h3>Zespół</h3>
          {a.team.length === 0 ? <p className="muted small">Brak aktywności w wybranym okresie.</p> : (
            <table><thead><tr><th>Osoba</th><th>Zrobione</th><th>Odłożone</th><th>Odrzucone</th><th>Wartość zrobionych</th><th>Ostatnio</th></tr></thead>
              <tbody>{a.team.map((t) => (
                <tr key={t.name}><td>{t.name}</td><td>{t.done}</td><td>{t.snoozed}</td><td>{t.dismissed}</td><td>{pln(t.value_done)}/dzień</td><td className="muted small">{t.last_at ? new Date(t.last_at).toLocaleString("pl-PL") : "—"}</td></tr>
              ))}</tbody></table>
          )}
        </div>
        <div style={{ flex: 1, minWidth: 320 }}>
          <h3>Importy</h3>
          <table><thead><tr><th>Źródło</th><th>Dane do</th><th>Import</th><th>Wiersze</th></tr></thead>
            <tbody>{Object.entries(a.data.imports).map(([src, b]) => (
              <tr key={src} className={b ? "" : "off"}><td>{SRC[src] || src}</td><td>{b?.date_max || "—"}</td><td className="muted small">{b ? new Date(b.imported_at).toLocaleDateString("pl-PL") : "brak"}</td><td>{b?.rows ?? "—"}</td></tr>
            ))}</tbody></table>
          {a.flagged_rules.length > 0 && (
            <div style={{ marginTop: 10 }}><h3>Reguły do przeglądu</h3>
              {a.flagged_rules.map((r) => <div key={r.rule_id} className="small"><span className="badge high">{Math.round(r.dismiss_rate * 100)}% odrzuceń</span> {r.rule_id} — {r.name}</div>)}
            </div>
          )}
        </div>
      </div>
    </div>
  );
}
