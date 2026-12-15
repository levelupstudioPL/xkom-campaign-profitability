import { useCallback, useEffect, useState } from "react";
import { api, ApiError, pln, type Card, type User } from "../api";
import { CardItem } from "./CardItem";

export default function History({ account, claude }: { account: string; user: User; claude: boolean }) {
  const [cards, setCards] = useState<Card[]>([]);
  const [recovered, setRecovered] = useState(0);
  const [counts, setCounts] = useState<Record<string, number>>({});
  const [days, setDays] = useState(30);
  const [mine, setMine] = useState(false);
  const [status, setStatus] = useState("");
  const [error, setError] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const r = await api.history(account, days, mine);
      setCards(r.cards); setRecovered(r.recovered_pln_per_day); setCounts(r.counts); setError(null);
    } catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
  }, [account, days, mine]);
  useEffect(() => { load(); }, [load]);

  const visible = cards.filter((c) => !status || c.status === status);
  return (
    <div>
      <h1>Historia</h1>
      <div className="grid-kpi">
        <div className="kpi"><div className="v">{counts.done ?? 0}</div><div className="l">Zrobione</div></div>
        <div className="kpi"><div className="v">{counts.open ?? 0}</div><div className="l">Otwarte</div></div>
        <div className="kpi"><div className="v">{counts.snoozed ?? 0}</div><div className="l">Odłożone</div></div>
        <div className="kpi"><div className="v">{counts.dismissed ?? 0}</div><div className="l">Odrzucone</div></div>
        <div className="kpi"><div className="v">{pln(recovered)}</div><div className="l">Odzyskane / dzień (zweryfikowane)</div></div>
      </div>
      <div className="row" style={{ marginBottom: 10 }}>
        <select value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 140 }}>
          {[7, 14, 30, 90].map((d) => <option key={d} value={d}>ostatnie {d} dni</option>)}
        </select>
        <select value={status} onChange={(e) => setStatus(e.target.value)} style={{ width: 160 }}>
          <option value="">wszystkie statusy</option><option value="done">zrobione</option><option value="open">otwarte</option>
          <option value="snoozed">odłożone</option><option value="dismissed">odrzucone</option>
        </select>
        <label style={{ margin: 0 }}><input type="checkbox" checked={mine} onChange={(e) => setMine(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />tylko moje</label>
      </div>
      {error && <div className="error">{error}</div>}
      {visible.length === 0 && <div className="empty panel">Brak kart w tym zakresie.</div>}
      {visible.map((c) => <CardItem key={c.id} card={c} showStatus claude={claude} onChange={(n) => setCards((cs) => cs.map((x) => (x.id === n.id ? { ...n, status_by_name: x.status_by_name } : x)))} />)}
    </div>
  );
}
