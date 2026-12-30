import { useState } from "react";
import { api, ApiError, pln, type Card } from "../api";
import { REASONS, reasonLabel } from "../reasons";

const SEV_PL: Record<string, string> = { critical: "Krytyczna", high: "Wysoka", medium: "Średnia", low: "Niska" };
const CAT_PL: Record<string, string> = { KOSZT: "Koszt", STRAT: "Strategia", CONT: "Content", KW: "Słowa", LAND: "Landing", FEED: "Feed", TRK: "Tracking", CENA: "Cena" };
const STATUS_PL: Record<string, string> = { open: "Otwarta", done: "Zrobione", snoozed: "Odłożona", dismissed: "Odrzucona", expired: "Wygasła" };

export function CardItem({ card, onChange, defaultOpen = false, showStatus = false, claude = false }:
  { card: Card; onChange: (c: Card) => void; defaultOpen?: boolean; showStatus?: boolean; claude?: boolean }) {
  const [open, setOpen] = useState(defaultOpen);
  const [ai, setAi] = useState<{ kind: string; text: string; data?: any } | null>(null);
  const [aiBusy, setAiBusy] = useState(false);
  const [question, setQuestion] = useState("");
  const askClaude = async (kind: "rsa_headlines" | "negatives" | "explain" | "ask") => {
    setAiBusy(true); setError(null);
    try {
      const r = kind === "ask" ? { kind: "ask", text: (await api.ask(card.id, question)).text } : await api.suggest(card.id, kind);
      setAi(r);
    } catch (e) { setError(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setAiBusy(false); }
  };
  const copyText = async (t: string) => { try { await navigator.clipboard.writeText(t); } catch { /* brak schowka */ } };
  const [dialog, setDialog] = useState<"snooze" | "dismiss" | null>(null);
  const [busy, setBusy] = useState(false);
  const [error, setError] = useState<string | null>(null);
  const [comment, setComment] = useState("");
  const [snooze, setSnooze] = useState(3);
  const [reason, setReason] = useState("")   // bez domyślnego powodu: odrzucenie wymaga świadomego wyboru;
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
  const picked = REASONS.find((r) => r.key === reason);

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
                : vr.status === "worse" ? `pogorszenie — ${vr.metric} ${fmtNum(vr.before)} → ${fmtNum(vr.after)}; sprawdź zmianę`
                : vr.status === "skipped" ? "bez weryfikacji (reguła nie ma metryki)"
                : "brak danych do weryfikacji"}
              {vr.control?.ratio != null && (
                <div className="muted small">Skorygowane o zmianę {vr.control.objects} podobnych obiektów, których nikt nie ruszał ({vr.control.ratio > 1 ? "+" : ""}{Math.round((vr.control.ratio - 1) * 100)}% w tym czasie) — po korekcie {fmtNum(vr.control.adjusted_after)}.</div>
              )}
              {vr.change && (
                <div className="muted small">{vr.change.found
                  ? `Zmiana w Google Ads: tak — ${vr.change.count}× od ${vr.change.first_at}${vr.change.users?.length ? ` (${vr.change.users.join(", ")})` : ""}${vr.change.fields?.length ? `: ${vr.change.fields.slice(0, 4).join(", ")}` : ""}`
                  : "Zmiana w Google Ads: nie znaleziono zmian w tej kampanii po oznaczeniu „Zrobione”."}</div>
              )}
            </div>
          )}
          {card.status === "done" && !vr && card.verify_due && <div className="verify">Zrobione{card.status_by_name ? ` przez ${card.status_by_name}` : ""} — weryfikacja efektu {card.verify_due}{card.comment ? ` · „${card.comment}”` : ""}</div>}
          {card.status === "snoozed" && <div className="verify">Odłożona do {card.snooze_until}</div>}
          {card.status === "dismissed" && <div className="verify">Odrzucona: {reasonLabel(card.dismiss_reason)}{card.comment ? ` · „${card.comment}”` : ""}</div>}
          {claude && (
            <div className="ai">
              <div className="row" style={{ gap: 6 }}>
                <span className="small muted">Claude:</span>
                <button className="small" disabled={aiBusy} onClick={() => askClaude("explain")}>Dlaczego to problem?</button>
                {card.action.llm_suggest === "rsa_headlines" && <button className="small" disabled={aiBusy} onClick={() => askClaude("rsa_headlines")}>Zaproponuj nagłówki RSA</button>}
                {(card.rule_id === "REC-KW-01" || card.rule_id === "REC-KW-04") && <button className="small" disabled={aiBusy} onClick={() => askClaude("negatives")}>Pogrupuj wykluczenia</button>}
                <input value={question} onChange={(e) => setQuestion(e.target.value)} placeholder="zadaj pytanie o tę kartę…" style={{ width: 260, padding: "4px 8px" }} onKeyDown={(e) => { if (e.key === "Enter" && question.length > 2) askClaude("ask"); }} />
                <button className="small" disabled={aiBusy || question.length < 3} onClick={() => askClaude("ask")}>Zapytaj</button>
                {aiBusy && <span className="muted small">myślę…</span>}
              </div>
              {ai && ai.kind === "rsa_headlines" && ai.data ? (
                <div className="ai-out">
                  <b>Nagłówki (≤30 zn.)</b><div className="copy">{ai.data.headlines?.map((h: string, i: number) => <code key={i} title="kliknij, by skopiować" onClick={() => copyText(h)}>{h}</code>)}</div>
                  <b>Opisy (≤90 zn.)</b><div className="copy">{ai.data.descriptions?.map((d: string, i: number) => <code key={i} onClick={() => copyText(d)}>{d}</code>)}</div>
                  {ai.data.pinned_brand_headline && <p className="small">Do przypięcia: <code onClick={() => copyText(ai.data.pinned_brand_headline)}>{ai.data.pinned_brand_headline}</code></p>}
                  {ai.data.notes && <p className="small muted">{ai.data.notes}</p>}
                  <button className="small" onClick={() => copyText([...(ai.data.headlines || []), "", ...(ai.data.descriptions || [])].join("\n"))}>Kopiuj wszystko</button>
                </div>
              ) : ai && ai.kind === "negatives" && ai.data ? (
                <div className="ai-out">
                  {ai.data.groups?.map((g: any, i: number) => <div key={i}><b>{g.name}</b> <span className="badge">{g.match_type}</span><div className="copy">{g.terms?.map((t: string, j: number) => <code key={j} onClick={() => copyText(t)}>{t}</code>)}<button className="small" onClick={() => copyText((g.terms || []).join("\n"))}>Kopiuj grupę</button></div></div>)}
                  {ai.data.keep?.length > 0 && <p className="small"><b>Nie wykluczaj:</b> {ai.data.keep.map((k: any) => `${k.term} (${k.why})`).join("; ")}</p>}
                  {ai.data.notes && <p className="small muted">{ai.data.notes}</p>}
                </div>
              ) : ai ? (
                <div className="ai-out summary-text">{ai.text}</div>
              ) : null}
              <p className="muted small" style={{ margin: "4px 0 0" }}>Propozycje do sprawdzenia przez Ciebie — Claude dostaje tylko metryki tej karty, bez danych osobowych.</p>
            </div>
          )}
          {error && <div className="error">{error}</div>}
          <div className="actions">
            {card.status !== "done" && <button className="primary" disabled={busy} onClick={() => act({ status: "done" })}>Zrobione</button>}
            {card.status === "open" && <button disabled={busy} onClick={() => { setComment(""); setError(null); setDialog("snooze"); }}>Odłóż</button>}
            {card.status === "open" && <button disabled={busy} onClick={() => { setReason(""); setComment(""); setForever(false); setError(null); setDialog("dismiss"); }}>Odrzuć</button>}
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
                <h2>Dlaczego odrzucasz to zadanie?</h2>
                <div className="reasons" role="radiogroup" aria-label="Powód odrzucenia">
                  {REASONS.map((r) => (
                    <label key={r.key} className={reason === r.key ? "chosen" : ""}>
                      <input type="radio" name={`reason-${card.id}`} checked={reason === r.key} onChange={() => setReason(r.key)} />{r.label}
                    </label>
                  ))}
                </div>
                {picked && <>
                  <div className="field"><label>{picked.ask}{picked.key === "other" ? "" : " (opcjonalnie)"}</label>
                    <textarea rows={2} maxLength={1000} value={comment} onChange={(e) => setComment(e.target.value)} /></div>
                  <p className="muted small">{forever && picked.key !== "blocked" ? "Zadanie nie wróci już dla tego obiektu." : picked.effect}</p>
                </>}
                {error && <div className="error">{error}</div>}
                {picked && picked.key !== "blocked" && <div className="field"><label><input type="checkbox" checked={forever} onChange={(e) => setForever(e.target.checked)} style={{ width: "auto", marginRight: 6 }} />Nie pokazuj więcej tej reguły dla tego obiektu</label></div>}
                <div className="actions"><button className="primary" disabled={busy || !picked || (picked.key === "other" && comment.trim().length < 3)} onClick={() => act({ status: "dismissed", dismiss_reason: reason, comment: comment.trim(), mute_forever: forever && reason !== "blocked" })}>Odrzuć zadanie</button><button onClick={() => setDialog(null)}>Anuluj</button></div>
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
