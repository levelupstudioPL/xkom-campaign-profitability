import { useEffect, useState } from "react";
import { api, type RuleStat } from "../api";

// P0-6: trafność reguł z decyzji zespołu (60 dni). Trafność = zrobione / (zrobione + „reguła się myli” + „złe dane”).
const REASONS: Record<string, string> = { intended: "celowe", bad_rule: "reguła się myli", bad_data: "złe dane", other: "inne" };
const pct = (v: number | null) => (v == null ? "—" : `${Math.round(v * 100)}%`);

export default function RuleQuality({ account }: { account: string }) {
  const [rows, setRows] = useState<RuleStat[] | null>(null);
  useEffect(() => { api.ruleStats(account).then((r) => setRows(r.rules)).catch(() => setRows(null)); }, [account]);
  if (!rows) return null;
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Trafność reguł (60 dni)</h2>
      <p className="muted small">Z decyzji zespołu na kartach z listy. <b>Trafność</b> = zrobione / (zrobione + odrzucone jako „reguła się myli” lub „złe dane”). <b>Skuteczność</b> = poprawa po weryfikacji / wszystkie zweryfikowane. Najpierw reguły do przeglądu.</p>
      {rows.length === 0 ? <p className="muted">Jeszcze brak decyzji na kartach — statystyka pojawi się po kilku dniach pracy z listą.</p> : (
        <table>
          <thead><tr><th>Reguła</th><th>Na liście</th><th>Zrobione</th><th>Odłożone</th><th>Odrzucone (powody)</th><th>Bez reakcji</th><th>Trafność</th><th>Skuteczność</th><th></th></tr></thead>
          <tbody>{rows.map((r) => (
            <tr key={r.rule_id}>
              <td><b>{r.rule_id}</b><br /><span className="small">{r.name}</span></td>
              <td>{r.shown}</td><td>{r.done}</td><td>{r.snoozed}</td>
              <td>{r.dismissed}{r.dismissed > 0 && <div className="muted small">{Object.entries(r.reasons).map(([k, v]) => `${REASONS[k] || k}: ${v}`).join(", ")}</div>}</td>
              <td>{r.open + r.expired}</td>
              <td>{pct(r.precision)}</td>
              <td>{pct(r.hit_rate)}{r.improved + r.no_change + r.worse > 0 && <div className="muted small">{r.improved}/{r.improved + r.no_change + r.worse}</div>}</td>
              <td>{r.flag && <span className="tag-flag">{r.flag}</span>}</td>
            </tr>
          ))}</tbody>
        </table>
      )}
    </div>
  );
}
