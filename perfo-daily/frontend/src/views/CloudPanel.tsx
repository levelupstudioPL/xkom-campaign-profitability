import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type CloudRun, type CloudStatus } from "../api";

// Wersja bez serwera: poranny cykl w GitHub Actions w prywatnym repo (sekrety, workflow, dane — jednym kliknięciem).
const STATUS: Record<string, string> = { success: "udany", failure: "błąd", cancelled: "przerwany", skipped: "pominięty" };

function runLabel(r: CloudRun) {
  if (r.status !== "completed") return r.status === "queued" ? "w kolejce" : "trwa…";
  return STATUS[r.conclusion ?? ""] ?? (r.conclusion || "zakończony");
}

export default function CloudPanel() {
  const [st, setSt] = useState<CloudStatus | null>(null);
  const [repo, setRepo] = useState("levelupstudioPL/perfo-daily-cloud");
  const [token, setToken] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const load = useCallback(async () => {
    try { const s = await api.cloudStatus(); setSt(s); if (s.repo) setRepo(s.repo); } catch { /* brak uprawnień */ }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!st?.runs?.some((r) => r.status !== "completed")) return;
    const t = setTimeout(load, 20000);
    return () => clearTimeout(t);
  }, [st, load]);

  const send = async (firstDays: string | null) => {
    setBusy(true); setMsg({});
    try {
      const r = await api.cloudSetup({ repo: repo.trim(), token: token.trim() || undefined, first_days: firstDays });
      setToken("");
      setMsg({ ok: r.started ? "Wysłane. Pierwszy przebieg ruszył — pobranie 90 dni potrwa ok. 20–40 min." : "Ustawienia w chmurze zaktualizowane." });
      await load();
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  if (!st) return null;
  const last = st.runs?.[0];
  // raport dotyczy zakończonego przebiegu; zielony GitHub bez kompletu danych = „częściowy”
  const rep = st.report && last && st.report.run_id === String(last.id) ? st.report : null;
  const partial = last?.conclusion === "success" && rep != null && rep.status !== "ok";
  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Chmura — poranny cykl bez włączonego komputera</h2>
      <p className="muted small">Cykl (pobranie z Google, przeliczenie list, weryfikacja, raport mailowy) działa codziennie ok. 7:00
        w GitHub Actions w <b>prywatnym</b> repo. Aplikacja wysyła tam ustawienia, klucze i połączenie Google jako zaszyfrowane sekrety.
        Po zmianie ustawień, odbiorców raportu, użytkowników albo kalibracji kliknij „Zaktualizuj ustawienia w chmurze”.</p>
      {!st.configured && (
        <ol className="small">
          <li>Na GitHubie utwórz <b>prywatne</b>, puste repo, np. <code>levelupstudioPL/perfo-daily-cloud</code>.</li>
          <li>Utwórz token (Settings → Developer settings → Fine-grained tokens) tylko do tego repo, z uprawnieniami
            <b> Actions</b>, <b>Contents</b>, <b>Secrets</b> i <b>Workflows</b>: Read and write.</li>
          <li>Wpisz poniżej i kliknij „Przenieś do chmury”.</li>
        </ol>
      )}
      <div className="field"><label>Repo (prywatne)</label><input value={repo} onChange={(e) => setRepo(e.target.value)} /></div>
      <div className="field"><label>Token GitHub {st.configured && <span className="muted">(puste = zapamiętany)</span>}</label>
        <input type="password" autoComplete="off" value={token} onChange={(e) => setToken(e.target.value)} placeholder="github_pat_…" /></div>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      <div style={{ display: "flex", gap: 8, flexWrap: "wrap" }}>
        {!st.configured && <button className="primary" disabled={busy || !repo || !token} onClick={() => send("90")}>{busy ? "Wysyłam…" : "Przenieś do chmury"}</button>}
        {st.configured && <>
          <button disabled={busy} onClick={() => send(null)}>Zaktualizuj ustawienia w chmurze</button>
          <button disabled={busy} onClick={() => send("")}>Uruchom cykl teraz</button>
        </>}
      </div>
      {st.error && <div className="error" style={{ marginTop: 8 }}>{st.error}</div>}
      {last && <p className="small" style={{ marginTop: 8 }}>Ostatni przebieg: <b>{partial ? (rep.status === "error" ? "błąd" : "częściowy — brakuje części danych") : runLabel(last)}</b>
        {last.started_at && <> · {new Date(last.started_at).toLocaleString("pl-PL")}</>} · <a href={last.url} target="_blank" rel="noreferrer">log</a>
        {st.actions_url && <> · <a href={st.actions_url} target="_blank" rel="noreferrer">wszystkie</a></>}</p>}
      {rep && <p className="muted small">Karty: {Object.entries(rep.cards).map(([k, n]) => `${k} ${n ?? "—"}`).join(", ") || "brak"}
        {" · "}{rep.mail ? `raport mailowy: wysłano ${rep.mail.sent}${rep.mail.errors ? `, błędy ${rep.mail.errors}` : ""}` : "raport mailowy nie został wysłany (brak odbiorców albo serwera poczty)"}</p>}
      {partial && rep.problems.length > 0 && <div className="error"><ul style={{ margin: 0, paddingLeft: 18 }}>{rep.problems.map((p, i) => <li key={i} className="small">{p}</li>)}</ul></div>}
    </div>
  );
}
