import { useCallback, useEffect, useState } from "react";
import { api, ApiError, dateTime, type Account, type Dismissals, type FeedbackItem, type FeedbackList } from "../api";
import { reasonLabel } from "../reasons";

// Główny feedback do aplikacji: zgłoszenia zespołu z odpowiedziami + zebrane powody odrzuceń zadań (dla prowadzących).
const KINDS: [string, string, string][] = [
  ["bug", "Błąd", "Co się stało i czego się spodziewasz? W którym miejscu aplikacji?"],
  ["idea", "Pomysł", "Czego Ci brakuje i w czym by to pomogło?"],
  ["question", "Pytanie", "O co chcesz zapytać?"],
  ["praise", "Działa dobrze", "Co się sprawdza i warto to zostawić?"],
];
const KIND_PL = Object.fromEntries(KINDS.map(([k, v]) => [k, v]));
const STATUS_PL: Record<string, string> = { new: "Nowe", planned: "Zaplanowane", done: "Zrobione", rejected: "Nie zrobimy" };
const RATING = ["", "bardzo słabo", "słabo", "średnio", "dobrze", "bardzo dobrze"];

export default function Feedback({ account, accounts, onChanged }: { account: string; accounts: Account[]; onChanged: () => void }) {
  const [list, setList] = useState<FeedbackList | null>(null);
  const [dis, setDis] = useState<Dismissals | null>(null);
  const [days, setDays] = useState(30);
  const [filter, setFilter] = useState("");
  const [kind, setKind] = useState("");
  const [text, setText] = useState("");
  const [rating, setRating] = useState(0);
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});

  const load = useCallback(async () => {
    try { setList(await api.feedback()); onChanged(); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Nie udało się wczytać zgłoszeń" }); }
  }, [onChanged]);
  useEffect(() => { load(); }, [load]);
  const manage = !!list?.can_manage;
  useEffect(() => { if (manage) api.dismissals(days).then(setDis).catch(() => setDis(null)); }, [manage, days]);

  const send = async () => {
    setBusy(true); setMsg({});
    try {
      await api.feedbackSend({ kind, text: text.trim(), rating: rating || undefined, account });
      setText(""); setRating(0); setKind("");
      setMsg({ ok: "Dziękujemy. Odpowiedź pojawi się na tej stronie." });
      await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Nie udało się wysłać" }); }
    finally { setBusy(false); }
  };
  const accName = (k: string | null) => accounts.find((a) => a.key === k)?.name ?? k;
  const items = (list?.items ?? []).filter((i) => !filter || i.status === filter);

  return (
    <div>
      <h1>Feedback</h1>
      <p className="muted">Powiedz, co działa, a co przeszkadza w Perfo Daily. Uwagi do pojedynczego zadania zostaw przy nim, przyciskiem „Odrzuć”.</p>

      <div className="panel" style={{ marginBottom: 12 }}>
        <h2>Nowe zgłoszenie</h2>
        <div className="choices" role="radiogroup" aria-label="Rodzaj zgłoszenia">
          {KINDS.map(([k, v]) => <button key={k} role="radio" aria-checked={kind === k} className={kind === k ? "chosen" : ""} onClick={() => setKind(k)}>{v}</button>)}
        </div>
        <div className="field"><label htmlFor="fb-text">Treść</label>
          <textarea id="fb-text" rows={4} maxLength={4000} value={text} onChange={(e) => setText(e.target.value)}
            placeholder={KINDS.find(([k]) => k === kind)?.[2] ?? "Najpierw wybierz rodzaj zgłoszenia"} /></div>
        <div className="field"><label>Jak ogólnie pracuje Ci się z aplikacją? (opcjonalnie)</label>
          <div className="choices" role="radiogroup" aria-label="Ocena aplikacji">
            {[1, 2, 3, 4, 5].map((n) => <button key={n} role="radio" aria-checked={rating === n} aria-label={`${n} — ${RATING[n]}`} className={rating === n ? "chosen" : ""} onClick={() => setRating(rating === n ? 0 : n)}>{n}</button>)}
            <span className="muted small">{rating ? RATING[rating] : "1 = bardzo słabo, 5 = bardzo dobrze"}</span>
          </div></div>
        {msg.err && <div className="error">{msg.err}</div>}
        {msg.ok && <div className="ok">{msg.ok}</div>}
        <button className="primary" disabled={busy || !kind || text.trim().length < 3} onClick={send}>{busy ? "Wysyłam…" : "Wyślij"}</button>
      </div>

      <div className="panel" style={{ marginBottom: 12 }}>
        <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
          <h2 style={{ margin: 0 }}>{manage ? "Zgłoszenia zespołu" : "Twoje zgłoszenia"}</h2>
          <div className="row">
            {manage && list?.avg_rating != null && <span className="small">Średnia ocena <b>{list.avg_rating.toLocaleString("pl-PL")}</b>/5 <span className="muted">(ocen: {list.ratings})</span></span>}
            <select aria-label="Filtr statusu" value={filter} onChange={(e) => setFilter(e.target.value)} style={{ width: 150 }}>
              <option value="">wszystkie</option>{Object.entries(STATUS_PL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}
            </select>
          </div>
        </div>
        {items.length === 0 ? <p className="muted">{filter ? "Brak zgłoszeń z tym statusem." : "Nie ma jeszcze zgłoszeń."}</p>
          : items.map((i) => <Item key={i.id} item={i} manage={manage} accName={accName(i.account)} onSaved={load} />)}
      </div>

      {manage && dis && (
        <div className="panel">
          <div className="row" style={{ justifyContent: "space-between", marginBottom: 8 }}>
            <h2 style={{ margin: 0 }}>Dlaczego zespół odrzuca zadania</h2>
            <select aria-label="Okres" value={days} onChange={(e) => setDays(Number(e.target.value))} style={{ width: 150 }}>
              {[7, 30, 90].map((d) => <option key={d} value={d}>ostatnie {d} dni</option>)}
            </select>
          </div>
          {dis.total === 0 ? <p className="muted">W tym okresie nikt nie odrzucił zadania.</p> : (
            <>
              <table style={{ marginBottom: 12 }}><tbody>
                {Object.entries(dis.counts).sort((a, b) => b[1] - a[1]).map(([k, n]) => (
                  <tr key={k}><td style={{ width: "45%" }}>{reasonLabel(k)}</td><td style={{ width: 90 }}><b>{n}</b> <span className="muted small">{Math.round((n / dis.total) * 100)}%</span></td>
                    <td><div className="bar"><div style={{ width: `${(n / dis.total) * 100}%` }} /></div></td></tr>))}
              </tbody></table>
              <table>
                <thead><tr><th>Zadanie</th><th>Powód</th><th>Kto i kiedy</th></tr></thead>
                <tbody>{dis.cards.map((c) => (
                  <tr key={c.id}><td>{c.title}<div className="muted small">{accName(c.account)} · {c.rule_id}{c.campaign_name ? ` · ${c.campaign_name}` : ""}</div></td>
                    <td>{reasonLabel(c.reason)}{c.comment && <div className="small">„{c.comment}”</div>}</td>
                    <td className="small">{c.by}<div className="muted">{c.at ? dateTime(c.at) : ""}</div></td></tr>))}
                </tbody>
              </table>
            </>
          )}
        </div>
      )}
    </div>
  );
}

function Item({ item, manage, accName, onSaved }: { item: FeedbackItem; manage: boolean; accName: string | null; onSaved: () => Promise<void> }) {
  const [edit, setEdit] = useState(false);
  const [reply, setReply] = useState(item.reply ?? "");
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState("");
  const save = async (body: { status?: string; reply?: string }) => {
    setBusy(true); setErr("");
    try { await api.feedbackUpdate(item.id, body); setEdit(false); await onSaved(); }
    catch (e) { setErr(e instanceof ApiError ? e.message : "Błąd zapisu"); }
    finally { setBusy(false); }
  };
  return (
    <div className="feedback-item">
      <div className="row" style={{ justifyContent: "space-between" }}>
        <span><b>{KIND_PL[item.kind] ?? item.kind}</b>{item.rating ? <span className="muted small"> · ocena {item.rating}/5</span> : null}
          <span className="muted small"> · {item.mine ? "Ty" : item.user_name} · {dateTime(item.created_at)}{accName ? ` · ${accName}` : ""} · v{item.version}</span></span>
        {manage ? <select aria-label="Status zgłoszenia" disabled={busy} value={item.status} onChange={(e) => save({ status: e.target.value })} style={{ width: 140 }}>
          {Object.entries(STATUS_PL).map(([k, v]) => <option key={k} value={k}>{v}</option>)}</select>
          : <span className="badge">{STATUS_PL[item.status] ?? item.status}</span>}
      </div>
      <p className="summary-text" style={{ whiteSpace: "pre-wrap", margin: "6px 0" }}>{item.text}</p>
      {item.reply && !edit && <div className="verify" style={{ whiteSpace: "pre-wrap" }}><b>{item.reply_by_name ?? "Odpowiedź"}:</b> {item.reply}</div>}
      {err && <div className="error">{err}</div>}
      {manage && !edit && <button className="ghost small" onClick={() => { setReply(item.reply ?? ""); setEdit(true); }}>{item.reply ? "Zmień odpowiedź" : "Odpowiedz"}</button>}
      {manage && edit && <>
        <textarea aria-label="Odpowiedź" rows={2} value={reply} onChange={(e) => setReply(e.target.value)} />
        <div className="actions"><button className="primary small" disabled={busy} onClick={() => save({ reply })}>Zapisz odpowiedź</button><button className="small" onClick={() => setEdit(false)}>Anuluj</button></div>
      </>}
    </div>
  );
}
