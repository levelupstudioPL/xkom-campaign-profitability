import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Rule } from "../api";
import RuleQuality from "./RuleQuality";

export default function Rules({ account, canManage }: { account: string; canManage: boolean }) {
  const [rules, setRules] = useState<Rule[]>([]);
  const [error, setError] = useState<string | null>(null);
  const [edits, setEdits] = useState<Record<string, Record<string, string>>>({});
  const [saving, setSaving] = useState<string | null>(null);

  const load = useCallback(async () => {
    try { setRules(await api.rules(account)); setError(null); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
  }, [account]);
  useEffect(() => { load(); }, [load]);

  const toggle = async (r: Rule) => {
    setSaving(r.id);
    try { await api.setRule(r.id, account, { enabled: !r.enabled }); await load(); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setSaving(null); }
  };
  const saveParams = async (r: Rule) => {
    const e = edits[r.id] || {};
    const params: Record<string, number> = {};
    for (const [k, v] of Object.entries(e)) { const n = Number(String(v).replace(",", ".")); if (!Number.isNaN(n)) params[k] = n; }
    if (!Object.keys(params).length) return;
    setSaving(r.id);
    try { await api.setRule(r.id, account, { params }); setEdits((x) => ({ ...x, [r.id]: {} })); await load(); }
    catch (err) { setError(err instanceof ApiError ? err.message : "Błąd"); }
    finally { setSaving(null); }
  };

  const groups = rules.reduce<Record<string, Rule[]>>((acc, r) => { (acc[r.category] ||= []).push(r); return acc; }, {});
  return (
    <div>
      <h1>Reguły i progi — {account}</h1>
      <p className="muted small">Statystyki z ostatnich 30 dni. Reguła z ponad 40% odrzuceń jest flagowana do przeglądu. {canManage ? "Zmiana progu działa od następnego przeliczenia." : "Progi zmienia lead SEM."}</p>
      {error && <div className="error">{error}</div>}
      {canManage && <RuleQuality account={account} />}
      {Object.entries(groups).map(([cat, rs]) => (
        <div className="panel" key={cat} style={{ marginBottom: 12 }}>
          <h2>{cat}</h2>
          <table>
            <thead><tr><th>Reguła</th><th>Poziom</th><th>Pilność</th><th>Progi</th><th>Kart</th><th>Zrobione</th><th>Odrzucone</th><th></th></tr></thead>
            <tbody>
              {rs.map((r) => (
                <tr key={r.id} className={r.enabled ? "" : "off"}>
                  <td><b>{r.id}</b><br />{r.name}{r.note && <div className="muted small">{r.note}</div>}<div className="muted small mono" style={{ marginTop: 4, wordBreak: "break-all" }}>{r.condition}</div></td>
                  <td>{r.level}<br /><span className="muted small">{r.window_days} dni</span></td>
                  <td>{r.severity}</td>
                  <td>
                    <div className="params">
                      {Object.entries(r.params).map(([k, v]) => (
                        <label key={k} style={{ margin: 0 }}>{k}<br />
                          <input disabled={!canManage} value={edits[r.id]?.[k] ?? String(v)} onChange={(e) => setEdits((x) => ({ ...x, [r.id]: { ...(x[r.id] || {}), [k]: e.target.value } }))} />
                        </label>
                      ))}
                      {canManage && Object.keys(edits[r.id] || {}).length > 0 && <button className="small" disabled={saving === r.id} onClick={() => saveParams(r)}>Zapisz</button>}
                    </div>
                  </td>
                  <td>{r.stats.cards}</td>
                  <td>{r.stats.done}</td>
                  <td>{r.stats.dismissed} {r.stats.flagged && <span className="badge high">przegląd</span>}</td>
                  <td>{canManage && <button className="small" disabled={saving === r.id} onClick={() => toggle(r)}>{r.enabled ? "Wyłącz" : "Włącz"}</button>}</td>
                </tr>
              ))}
            </tbody>
          </table>
        </div>
      ))}
    </div>
  );
}
