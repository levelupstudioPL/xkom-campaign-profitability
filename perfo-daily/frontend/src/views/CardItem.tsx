import { useState } from "react";
import { api, ApiError, pln, type Card } from "../api";

const SEV_PL: Record<string, string> = { critical: "Krytyczna", high: "Wysoka", medium: "Średnia", low: "Niska" };
const CAT_PL: Record<string, string> = { KOSZT: "Koszt", STRAT: "Strategia", CONT: "Content", KW: "Słowa", LAND: "Landing", FEED: "Feed", TRK: "Tracking" };
const STATUS_PL: Record<string, string> = { open: "Otwarta", done: "Zrobione", snoozed: "Odłożona", dismissed: "Odrzucona", expired: "Wygasła" };
const REASONS: [string, string][] = [["intended", "To celowe — tak ma być"], ["bad_rule", "Zła reguła / zły próg"], ["bad_data", "Złe dane"], ["other", "Inne"]];

export function CardItem({ card, onChange, defaultOpen = false, showStatus = false }:
  { card: Card; onChange: (c: Card) => void; defaultOpen?: boolean; showStatus?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const [dialog, setDialog] = useState<"snooze" | "dismiss" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [snooze, setSnooze] = useState(3);
  const [reason, setReason] = useState("intended");
  const [forever, setForever] = useState(false);
  const [copied, setCopied] = useState(false);

  const act = async (body: Parameters<typeof api.setStatus>[1]) => {
    setBusy(true); setError(null);
    try { onChange(await api.setStatus(card.id, body)); setDialog(null); }
    catch (e) { setError(e instanceof ApiError ? e.message : "Błąd zapisu"); }
    finally { setBusy(false); }
  };
  const copyAll = async () => {
    try { await navigator.clipboard.writeText(card.action.copy_items.join("\n")); setCopied(true); setTimeout(() => setCopied(false), 1500); } catch { /* brak schowka */ }
  };
  const openLink = (url: string) => {
    if (window.perfoDesktop) window.perfoDesktop.openExternal(url); else window.open(url, "_blank", "noopener");
  };
  const vr = card.verify_result;

  return (
    <div className={`card ${card.severity} ${card.status === "done" ? "done" : ""}`}>
      <div className="head" onClick={() => setOpen(!open)}>
        <div className="t">
          <div className="row" style={{ gap: 6, marginBottom: 4 }}>
            <span className={`badge ${card.severity}`}>{SEV_PL[card.severity]}</span>
            <span className="badge cat">{CAT_PL[card.category] || card.category}</span>
            {showStatus && card.status !== "open" && <span className="badge status">{STATUS_PL[card.status]}{card.status_by_name ? ` · ${card.status_by_name}` : ""}</span>}
            {card.novelty < 1 && card.status === "open" && <span className="badge">{card.novelty === 0.5 ? "wraca po odłożeniu" : "wraca po Zrobione"}</span>}
            <span className="muted small">{card.rule_id}</span>
          </div>
          <div className="title">{card.title}</div>
          <div className="obj">{card.campaign_name && card.object_level !== "campaign" ? `${card.campaign_name} › ` : ""}{card.object_name}</div>
        </div>
        <div className="val"><div className="v">{pln(card.value_pln)}/dzień</div><div className="muted small">w grze · pewność {Math.round(card.confidence * 100)}%</div></div>
      </div>
      {open && (
        <>
          <p className="summary-text">{card.summary}</p>
          <div className="body">
            <div>
              <h3>Dowód</h3>
              <div className="evidence">
                <span className="h">Metryka</span><span className="h">Teraz</span><span className="h">Baseline</span>
                {card.evidence.map((e, i) => (
                  <EvidenceRow key={i} label={e.label} value={e.value} baseline={e.baseline ?? undefined} source={e.source} />
                ))}
              </div>
              {card.related.length > 0 && (
                <div className="related">Powiązane sygnały: {card.related.map((r) => `${r.rule_id} — ${r.title}`).join("; ")}</div>
              )}
            </div>
            <div>
              <h3>Co zrobić</h3>
              <ol className="steps">{card.action.steps.map((s, i) => <li key={i}>{s}</li>)}</ol>
              {card.action.copy_items.length > 0 && (
                <div className="copy">
                  {card.action.copy_items.slice(0, 12).map((c, i) => <code key={i}>{c}</code>)}
                  {card.action.copy_items.length > 12 && <span className="muted small">+{card.action.copy_items.length - 12}</span>}
                  <button className="small" onClick={copyAll}>{copied ? "Skopiowano" : "Kopiuj listę"}</button>
                </div>
              )}
              {card.action.deep_link
                ? <p><button onClick={() => openLink(card.action.deep_link!)}>Otwórz w Google Ads ↗</button></p>
                : <p className="muted small">Deep link pojawi się po wpisaniu Customer ID konta w zakładce Dane.</p>}
            </div>
          </div>
          {vr && (
            <div className={`verify ${vr.status === "improved" ? "improved" : ""}`}>
              Weryfikacja ({vr.checked_on}): {vr.status === "improved" ? `poprawa — ${vr.metric} ${fmtNum(vr.before)} → ${fmtNum(vr.after)}, odzyskano ~${pln(vr.recovered_pln_per_day)}/dzień`
                : vr.status === "no_change" ? `bez poprawy — ${vr.metric} ${fmtNum(vr.before)} → ${fmtNum(vr.after)}; karta wróci`
                : "brak danych do weryfikacji"}
            </div>
          )}
          {card.status === "done" && !vr && card.verify_due && <div className="verify">Zrobione{card.status_by_name ? ` przez ${card.status_by_name}` : ""} — weryfikacja efektu {card.verify_due}{card.comment ? ` · „${card.comment}”` : ""}</div>}
          {card.status === "snoozed" && <div className="verify">Odłożona do {card.snooze_until}</div>}
          {card.status === "dismissed" && <div className="verify">Odrzucona: {REASONS.find((r) => r[0] === card.dismiss_reason)?.[1]}{card.comment ? ` · „${card.comment}”` : ""}</div>}
          {error && <div className="error">{error}</div>}
          <div className="actions">
            {card.status !== "done" && <button className="primary" disabled={busy} onClick={() => act({ status: "done" })}>Zrobione</button>}
            {card.status === "open" && <button disabled={busy} onClick={() => setDialog("snooze")}>Odłóż</button>}
            {card.status === "open" && <button disabled={busy} onClick={() => setDialog("dismiss")}>Odrzuć</button>}
            {card.status !== "open" && card.status !== "expired" && <button className="ghost" disabled={busy} onClick={() => act({ status: "open" })}>Przywróć</button>}
            <span className="muted small">score {Math.round(card.score).toLocaleString("pl-PL")}</span>
          </div>
        </>
      )}
      {dialog && (
        <div className="dialog" onClick={() => setDialog(null)}>
          <div className="box" onClick={(e) => e.stopPropagation()}>
            {dialog === "snooze" ? (
              <>
                <h2>Odłóż kartę</h2>
                <div className="field"><label>Na ile dni</label>
                  <select value={snooze} onChange={(e) => setSnooze(Number(e.target.value))}>
                    {[1, 2, 3, 7, 14].map((d) => <option key={d} value={d}>{d} {d === 1 ? "dzień" : "dni"}</option>)}
                  </select></div>
                <div className="field"><label>Komentarz (opcjonalnie)</label><input value={comment} onChange={(e) => setComment(e.target.value)} /></div>
                <div className="actions"><button className="primary" disabled={busy} onClick={() => act({ status: "snoozed", snooze_days: snooze, comment })}>Odłóż</button><button onClick={() => setDialog(null)}>Anuluj</button></div>
              </>
            ) : (
              <>
                <h2>Odrzuć kartę</h2>
                <p className="muted small">Powód uczy system: „celowe” wycisza regułę dla tego obiektu na 30 dni, „zła reguła” trafia do przeglądu progów.</p>
                <div className="field"><label>Powód</label>
                  <select value={reason} onChange={(e) => setReason(e.target.value)}>{REASONS.map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select></div>
                <div className="field"><label>Komentarz</label><input value={comment} onChange={(e) => setComment(e.target.value)} /></div>
                <div className="field"><label><input type="checkbox" checked={forever} onChange={(e) => setForever(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />Nie pokazuj więcej tej reguły dla tego obiektu</label></div>
                <div className="actions"><button className="primary" disabled={busy} onClick={() => act({ status: "dismissed", dismiss_reason: reason, comment, mute_forever: forever })}>Odrzuć</button><button onClick={() => setDialog(null)}>Anuluj</button></div>
              </>
            )}
          </div>
        </div>
      )}
    </div>
  );
}

function EvidenceRow({ label, value, baseline, source }: { label: string; value: string; baseline?: string; source?: string }) {
  return (<><span>{label}{source ? <span className="muted small"> · {source}</span> : null}</span><span><b>{value}</b></span><span className="b">{baseline ?? ""}</span></>);
}

function fmtNum(v: any) {
  if (v == null) return "—";
  const n = Number(v);
  return Math.abs(n) < 1 ? n.toFixed(3) : n.toLocaleString("pl-PL", { maximumFractionDigits: 1 });
}
