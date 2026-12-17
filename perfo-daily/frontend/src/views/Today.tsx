import BriefPanel from "./BriefPanel";
import { useCallback, useEffect, useState } from "react";
import { api, ApiError, pln, num, type Account, type Card, type Summary, type User } from "../api";
import { CardItem } from "./CardItem";

export default function Today({ account, acc, user, canManage, claude }: { account: string; acc?: Account; user: User; canManage: boolean; claude: boolean }) {
  const [runDate, setRunDate] = useState<string | null>(null);
  const [summary, setSummary] = useState<Summary | null>(null);
  const [cards, setCards] = useState<Card[]>([]);
  const [more, setMore] = useState(0);
  const [showAll, setShowAll] = useState(false);
  const [filter, setFilter] = useState<string>("");
  const [error, setError] = useState<string | null>(null);
  const [busy, setBusy] = useState(false);

  const load = useCallback(async () => {
    try {
      const r = await api.today(account, showAll);
      setRunDate(r.run_date); setSummary(r.summary); setCards(r.cards); setMore(r.more); setError(null);
      // integracja z aplikacją desktopową: licznik na ikonie + powiadomienie o nowej liście dnia
      if (window.perfoDesktop && r.summary) {
        window.perfoDesktop.setBadge(r.summary.open);
        const key = `perfo.lastRun.${account}`;
        if (r.run_date && localStorage.getItem(key) !== r.run_date) {
          localStorage.setItem(key, r.run_date);
          const crit = r.summary.open_by_severity?.critical || 0;
          window.perfoDesktop.notify(`Perfo Daily — ${acc?.name || account}`,
            `Nowa lista za ${r.run_date}: ${r.summary.open} kart${crit ? `, w tym ${crit} krytycznych` : ""}.`);
        }
      }
    } catch (e) { setError(e instanceof ApiError ? e.message : "Błąd połączenia"); }
  }, [account, showAll, acc?.name]);

  useEffect(() => { load(); }, [load]);
  useEffect(() => { const t = setInterval(load, 5 * 60 * 1000); return () => clearInterval(t); }, [load]);

  const runNow = async () => {
    setBusy(true);
    try { const r = await api.runPipeline(account); if (r.status !== "ok") setError(r.log.join(" ")); await load(); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setBusy(false); }
  };

  const onChange = (c: Card) => setCards((cs) => cs.map((x) => (x.id === c.id ? c : x)));
  const visible = cards.filter((c) => !filter || c.category === filter);
  const openCards = visible.filter((c) => c.status === "open");
  const doneCards = visible.filter((c) => c.status !== "open");
  const cats = Array.from(new Set(cards.map((c) => c.category)));

  if (error && !cards.length) return <div className="error">{error}</div>;
  if (!runDate) {
    return (
      <div className="empty panel">
        <h2>Brak listy dla konta {acc?.name || account}</h2>
        <p>Zaimportuj dane (zakładka Dane) i uruchom przeliczenie.</p>
        {canManage && <button className="primary" disabled={busy} onClick={runNow}>Przelicz teraz</button>}
      </div>
    );
  }

  return (
    <div>
      <div className="row" style={{ justifyContent: "space-between", marginBottom: 12 }}>
        <div><h1>Dziś — {acc?.name}</h1><span className="muted small">Dane za {runDate} · lista z przeliczenia {acc?.last_run?.finished_at ? new Date(acc.last_run.finished_at).toLocaleString("pl-PL") : runDate}</span></div>
        <div className="row">
          {canManage && <button disabled={busy} onClick={runNow}>{busy ? "Liczę…" : "Przelicz"}</button>}
          <button className="ghost" onClick={load}>Odśwież</button>
        </div>
      </div>
      <BriefPanel user={user} />
      {summary && (
        <div className="grid-kpi">
          <div className="kpi"><div className="v">{pln(summary.cost)}</div><div className="l">Koszt D-1 (Ads)</div></div>
          <div className="kpi"><div className="v">{pln(summary.revenue)}</div><div className="l">Przychód D-1 (GA4) · {summary.purchases} trans.</div></div>
          <div className="kpi"><div className="v">{num(summary.roas)}</div><div className="l">ROAS GA4 · cel {num(summary.target_roas)}</div></div>
          <div className="kpi"><div className="v">{summary.open} <span className="muted small">/ {summary.done} zrobione</span></div><div className="l">Kart otwartych · {summary.open_by_severity.critical} krytycznych</div></div>
          <div className="kpi"><div className="v">{pln(summary.value_open)}</div><div className="l">Wartość otwartych kart / dzień</div></div>
        </div>
      )}
      {error && <div className="error">{error}</div>}
      <div className="row" style={{ marginBottom: 10 }}>
        <button className={!filter ? "primary" : ""} onClick={() => setFilter("")}>Wszystkie</button>
        {cats.map((c) => <button key={c} className={filter === c ? "primary" : ""} onClick={() => setFilter(c)}>{c}</button>)}
        <span className="spacer" style={{ flex: 1 }} />
        {(more > 0 || showAll) && <label style={{ margin: 0 }}><input type="checkbox" checked={showAll} onChange={(e) => setShowAll(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />pokaż też {more > 0 ? `${more} poza listą` : "wszystkie"}</label>}
      </div>
      {openCards.length === 0 && doneCards.length === 0 && <div className="empty panel">Brak pilnych poprawek na dziś.</div>}
      {openCards.length === 0 && doneCards.length > 0 && <div className="ok">Wszystkie karty z dzisiejszej listy obsłużone.</div>}
      {openCards.map((c) => <CardItem key={c.id} card={c} onChange={onChange} claude={claude} />)}
      {doneCards.length > 0 && <h3 className="muted" style={{ marginTop: 16 }}>Obsłużone dziś</h3>}
      {doneCards.map((c) => <CardItem key={c.id} card={c} onChange={onChange} showStatus claude={claude} />)}
    </div>
  );
}
