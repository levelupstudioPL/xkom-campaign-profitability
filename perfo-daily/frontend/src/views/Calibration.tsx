import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type CalibrationHints } from "../api";

// P0-4: kalibracja konta — cele, marka, marże kategorii, dni promocji; obok rzeczywiste wartości z 28 dni.
const pct = (v: number | null | undefined) => (v == null ? "—" : `${Math.round(v * 1000) / 10}%`);
const num = (v: number | null | undefined, d = 2) => (v == null ? "—" : v.toLocaleString("pl-PL", { maximumFractionDigits: d }));

function toRanges(days: string[]): string {
  const ds = [...days].sort();
  const out: string[] = [];
  let start: string | null = null, prev: string | null = null;
  const next = (d: string) => { const x = new Date(d + "T12:00:00"); x.setDate(x.getDate() + 1); return x.toISOString().slice(0, 10); };
  for (const d of ds) {
    if (start && prev && next(prev) === d) { prev = d; continue; }
    if (start) out.push(start === prev ? start : `${start}..${prev}`);
    start = d; prev = d;
  }
  if (start) out.push(start === prev ? start : `${start}..${prev}`);
  return out.join("\n");
}

export default function Calibration({ account, onChanged }: { account: string; onChanged: () => void }) {
  const [cfg, setCfg] = useState<any>(null);
  const [hints, setHints] = useState<CalibrationHints | null>(null);
  const [margins, setMargins] = useState<{ k: string; v: string }[]>([]);
  const [promo, setPromo] = useState("");
  const [brands, setBrands] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});

  const load = useCallback(async () => {
    const c = await api.accountConfig(account);
    setCfg(c);
    setMargins(Object.entries(c.category_margins || {}).map(([k, v]) => ({ k, v: String(Math.round(Number(v) * 1000) / 10) })));
    setPromo(toRanges(c.promo_days || []));
    setBrands((c.excluded_brands || []).join(", "));
    try { setHints(await api.calibrationHints(account)); } catch { setHints(null); }
  }, [account]);
  useEffect(() => { load().catch((e) => setMsg({ err: e instanceof ApiError ? e.message : "Błąd" })); }, [load]);

  const addCategory = (cat: string) => {
    if (margins.some((m) => m.k === cat.toLowerCase())) return;
    setMargins([...margins, { k: cat.toLowerCase(), v: "" }]);
  };
  const save = async () => {
    setBusy(true); setMsg({});
    try {
      const cm: Record<string, number> = {};
      for (const m of margins) {
        const v = Number(String(m.v).replace(",", "."));
        if (m.k.trim() && !Number.isNaN(v) && v > 0) cm[m.k.trim()] = v / 100;
      }
      const body = {
        customer_id: cfg.customer_id, ga4_property: cfg.ga4_property, merchant_id: cfg.merchant_id || "",
        target_roas: Number(String(cfg.target_roas).replace(",", ".")), target_cpa: Number(String(cfg.target_cpa).replace(",", ".")),
        monthly_budget: Number(String(cfg.monthly_budget).replace(",", ".")), brand_pattern: cfg.brand_pattern,
        default_margin: Number(String(cfg.default_margin_pct ?? cfg.default_margin * 100).replace(",", ".")) / 100,
        excluded_brands: brands.split(",").map((s) => s.trim()).filter(Boolean),
        promo_days: promo.split(/[\n,;]+/).map((s) => s.trim()).filter(Boolean),
        category_margins: cm,
      };
      await api.updateAccount(account, body);
      await load();
      setMsg({ ok: "Zapisano. Zmiany działają od następnego przeliczenia — kliknij „Przelicz listę dnia”, żeby zobaczyć efekt od razu." });
      onChanged();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };

  if (!cfg) return null;
  const t = hints?.totals;
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Kalibracja konta</h2>
      <p className="muted small">Od tych wartości zależy, co reguły uznają za problem. Obok: rzeczywiste wyniki z ostatnich 28 dni
        {hints?.period ? ` (${hints.period.from} – ${hints.period.to}, bez ${hints.period.promo_days_excluded} dni promocji)` : ""}.</p>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      <div className="row">
        <div className="field" style={{ width: 200 }}><label>Google Ads Customer ID</label><input value={cfg.customer_id || ""} onChange={(e) => setCfg({ ...cfg, customer_id: e.target.value })} placeholder="123-456-7890" /></div>
        <div className="field" style={{ width: 160 }}><label>GA4 property ID</label><input value={cfg.ga4_property || ""} onChange={(e) => setCfg({ ...cfg, ga4_property: e.target.value })} /></div>
        <div className="field" style={{ width: 180 }}><label>Merchant Center ID</label><input value={cfg.merchant_id || ""} onChange={(e) => setCfg({ ...cfg, merchant_id: e.target.value.replace(/[^0-9]/g, "") })} placeholder="np. 123456789" /></div>
      </div>
      <div className="row">
        <div className="field" style={{ width: 150 }}><label>Cel ROAS</label><input value={cfg.target_roas} onChange={(e) => setCfg({ ...cfg, target_roas: e.target.value })} />
          <div className="muted small">teraz: {num(t?.roas)}</div></div>
        <div className="field" style={{ width: 150 }}><label>Cel CPA (zł)</label><input value={cfg.target_cpa} onChange={(e) => setCfg({ ...cfg, target_cpa: e.target.value })} />
          <div className="muted small">teraz: {num(t?.cpa)} zł</div></div>
        <div className="field" style={{ width: 170 }}><label>Budżet miesięczny (zł)</label><input value={cfg.monthly_budget} onChange={(e) => setCfg({ ...cfg, monthly_budget: e.target.value })} />
          <div className="muted small">28 dni: {num(t?.cost, 0)} zł</div></div>
        <div className="field" style={{ width: 170 }}><label>Fragment nazwy kampanii brand</label><input value={cfg.brand_pattern} onChange={(e) => setCfg({ ...cfg, brand_pattern: e.target.value })} /></div>
        <div className="field" style={{ width: 140 }}><label>Marża domyślna (%)</label><input value={cfg.default_margin_pct ?? String(Math.round(cfg.default_margin * 1000) / 10)} onChange={(e) => setCfg({ ...cfg, default_margin_pct: e.target.value })} />
          <div className="muted small">próg ROAS {cfg.default_margin ? num(1 / cfg.default_margin, 1) : "—"}</div></div>
      </div>
      <div className="field"><label>Marki wykluczane (po przecinku)</label><input value={brands} onChange={(e) => setBrands(e.target.value)} /></div>

      <h3 style={{ marginTop: 14 }}>Marże kategorii</h3>
      <p className="muted small">Marża decyduje o progu opłacalności (ROAS = 1 / marża). Kategoria pasuje, gdy jej nazwa jest fragmentem kategorii produktu (np. „laptop” obejmie „laptop 15" - 16"”).</p>
      <table>
        <thead><tr><th>Kategoria (fragment)</th><th style={{ width: 120 }}>Marża %</th><th style={{ width: 120 }}>Próg ROAS</th><th style={{ width: 40 }}></th></tr></thead>
        <tbody>
          {margins.map((m, i) => {
            const v = Number(String(m.v).replace(",", "."));
            return (
              <tr key={i}>
                <td><input value={m.k} onChange={(e) => setMargins(margins.map((x, j) => (j === i ? { ...x, k: e.target.value } : x)))} /></td>
                <td><input value={m.v} onChange={(e) => setMargins(margins.map((x, j) => (j === i ? { ...x, v: e.target.value } : x)))} placeholder="np. 8" /></td>
                <td className="muted">{v > 0 ? num(100 / v, 1) : "—"}</td>
                <td><button className="ghost small" onClick={() => setMargins(margins.filter((_, j) => j !== i))} title="Usuń">×</button></td>
              </tr>
            );
          })}
        </tbody>
      </table>
      <button className="small" onClick={() => setMargins([...margins, { k: "", v: "" }])}>+ kategoria</button>
      {hints && hints.categories.length > 0 && (
        <details style={{ marginTop: 8 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Kategorie produktów z największym kosztem (28 dni) — kliknij, żeby dodać</summary>
          <table className="small" style={{ marginTop: 6 }}>
            <thead><tr><th>Kategoria</th><th>Koszt</th><th>ROAS</th><th>Marża</th><th></th></tr></thead>
            <tbody>{hints.categories.map((c) => (
              <tr key={c.category}><td>{c.category}</td><td>{num(c.cost, 0)} zł</td><td>{num(c.roas)}</td><td>{pct(c.margin)}</td>
                <td>{c.margin == null && <button className="ghost small" onClick={() => addCategory(c.category)}>dodaj</button>}</td></tr>
            ))}</tbody>
          </table>
        </details>
      )}

      <h3 style={{ marginTop: 14 }}>Dni promocji</h3>
      <p className="muted small">Wyłączane z punktu odniesienia, żeby po Black Friday czy Dniu Darmowej Dostawy reguły nie alarmowały o „spadkach”. Jedna data lub zakres w wierszu: <code>2026-11-27</code> albo <code>2026-11-24..2026-12-01</code>.</p>
      <textarea rows={5} style={{ width: "100%", fontFamily: "monospace" }} value={promo} onChange={(e) => setPromo(e.target.value)} />
      <div style={{ marginTop: 10 }}><button className="primary" disabled={busy} onClick={save}>Zapisz kalibrację</button></div>
    </div>
  );
}
