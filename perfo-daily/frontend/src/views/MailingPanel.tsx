import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Recipient } from "../api";

// P1-6: lista mailingowa porannego raportu + ustawienia SMTP (admin).
export default function MailingPanel({ accounts }: { accounts: string[] }) {
  const [rec, setRec] = useState<Recipient[]>([]);
  const [saved, setSaved] = useState<Record<string, string>>({});
  const [smtp, setSmtp] = useState({ smtp_host: "", smtp_port: "", smtp_security: "starttls", smtp_user: "", smtp_password: "", smtp_from: "", brief_auto_send: "true" });
  const [nw, setNw] = useState({ email: "", name: "", accounts: [] as string[] });
  const [test, setTest] = useState("");
  const [busy, setBusy] = useState(false);
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const fail = (e: unknown) => setMsg({ err: e instanceof ApiError ? e.message : "Błąd" });

  const load = useCallback(async () => {
    try {
      setRec(await api.recipients());
      const s = (await api.googleStatus()).settings as Record<string, string>;
      setSaved(s);
      setSmtp({ smtp_host: s.smtp_host || "", smtp_port: s.smtp_port || "587", smtp_security: s.smtp_security || "starttls",
        smtp_user: s.smtp_user || "", smtp_password: "", smtp_from: s.smtp_from || "", brief_auto_send: s.brief_auto_send || "true" });
    } catch (e) { fail(e); }
  }, []);
  useEffect(() => { load(); }, [load]);

  const run = async (fn: () => Promise<string | void>) => {
    setBusy(true); setMsg({});
    try { const ok = await fn(); if (ok) setMsg({ ok }); await load(); } catch (e) { fail(e); } finally { setBusy(false); }
  };
  const saveSmtp = () => run(async () => {
    const body: Record<string, string> = { ...smtp };
    if (!body.smtp_password) delete body.smtp_password;
    await api.googleSettings(body);
    return "Zapisano ustawienia poczty.";
  });
  const add = () => run(async () => { await api.addRecipient(nw); setNw({ email: "", name: "", accounts: [] }); return "Dodano odbiorcę."; });
  const sendTest = () => run(async () => { const r = await api.briefSend(test); return r.errors.length ? `Błąd: ${r.errors.join("; ")}` : `Wysłano test na ${r.sent.join(", ")}.`; });
  const sendAll = () => run(async () => {
    if (!window.confirm(`Wysłać ostatni skrót do ${rec.filter((r) => r.active).length} odbiorców?`)) return;
    const r = await api.briefSend(); return `Wysłano do ${r.sent.length} odbiorców${r.errors.length ? `; błędy: ${r.errors.join("; ")}` : ""}.`;
  });

  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Raport mailowy</h2>
      <p className="muted small">Codziennie po porannym przeliczeniu odbiorcy dostają skrót dnia: podsumowanie (Claude, jeśli jest klucz API), listę najważniejszych kart per konto i pracę zespołu. Odbiorca przypisany do konta widzi tylko to konto.</p>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}

      <h3>Odbiorcy ({rec.length})</h3>
      {rec.length > 0 && (
        <table className="small"><tbody>{rec.map((r) => (
          <tr key={r.id}><td>{r.email}</td><td className="muted">{r.name || ""}</td><td className="muted">{r.accounts.length ? r.accounts.join(", ") : "wszystkie konta"}</td>
            <td style={{ width: 40 }}><button className="ghost small" disabled={busy} title="Usuń" onClick={() => run(async () => { await api.removeRecipient(r.id); return `Usunięto ${r.email}.`; })}>×</button></td></tr>
        ))}</tbody></table>
      )}
      <div className="row" style={{ alignItems: "flex-end", marginTop: 8 }}>
        <div className="field" style={{ width: 240 }}><label>E-mail</label><input value={nw.email} onChange={(e) => setNw({ ...nw, email: e.target.value })} /></div>
        <div className="field" style={{ width: 180 }}><label>Imię i nazwisko (opcjonalnie)</label><input value={nw.name} onChange={(e) => setNw({ ...nw, name: e.target.value })} /></div>
        <div className="field"><label>Konta</label>
          <div className="row" style={{ gap: 10 }}>{accounts.map((a) => (
            <label key={a} className="small" style={{ margin: 0 }}><input type="checkbox" style={{ width: "auto" }} checked={nw.accounts.includes(a)}
              onChange={(e) => setNw({ ...nw, accounts: e.target.checked ? [...nw.accounts, a] : nw.accounts.filter((x) => x !== a) })} /> {a}</label>
          ))}<span className="muted small">(nic = wszystkie)</span></div></div>
        <button disabled={busy || !nw.email} onClick={add}>Dodaj</button>
      </div>

      <details style={{ marginTop: 12 }}>
        <summary className="small" style={{ cursor: "pointer" }}>Serwer poczty (SMTP) — {saved.smtp_host ? <b>{saved.smtp_host}</b> : "nie ustawiony"}</summary>
        <p className="muted small">Dane skrzynki, z której idą raporty (np. perfo@cennyraport.pl na home.pl: serwer z panelu home.pl, port 465 + SSL albo 587 + STARTTLS, login = pełny adres e-mail). Hasło trafia do magazynu haseł systemu.</p>
        <div className="row">
          <div className="field" style={{ width: 220 }}><label>Serwer SMTP</label><input value={smtp.smtp_host} onChange={(e) => setSmtp({ ...smtp, smtp_host: e.target.value })} /></div>
          <div className="field" style={{ width: 90 }}><label>Port</label><input value={smtp.smtp_port} onChange={(e) => setSmtp({ ...smtp, smtp_port: e.target.value })} /></div>
          <div className="field" style={{ width: 130 }}><label>Szyfrowanie</label>
            <select value={smtp.smtp_security} onChange={(e) => setSmtp({ ...smtp, smtp_security: e.target.value })}><option value="starttls">STARTTLS</option><option value="ssl">SSL</option><option value="none">brak</option></select></div>
          <div className="field" style={{ width: 220 }}><label>Login</label><input value={smtp.smtp_user} onChange={(e) => setSmtp({ ...smtp, smtp_user: e.target.value })} /></div>
          <div className="field" style={{ width: 200 }}><label>Hasło {saved.smtp_password ? `(zapisane ${saved.smtp_password})` : ""}</label><input type="password" value={smtp.smtp_password} onChange={(e) => setSmtp({ ...smtp, smtp_password: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
          <div className="field" style={{ width: 280 }}><label>Nadawca</label><input value={smtp.smtp_from} onChange={(e) => setSmtp({ ...smtp, smtp_from: e.target.value })} placeholder="Perfo Daily <perfo@cennyraport.pl>" /></div>
        </div>
        <label className="small"><input type="checkbox" style={{ width: "auto" }} checked={smtp.brief_auto_send === "true"} onChange={(e) => setSmtp({ ...smtp, brief_auto_send: e.target.checked ? "true" : "false" })} /> Wysyłaj automatycznie co rano</label>
        <div style={{ marginTop: 8 }}><button className="primary" disabled={busy} onClick={saveSmtp}>Zapisz</button></div>
      </details>

      <div className="row" style={{ alignItems: "flex-end", marginTop: 12 }}>
        <div className="field" style={{ width: 240 }}><label>Wyślij test na adres</label><input value={test} onChange={(e) => setTest(e.target.value)} placeholder="ty@firma.pl" /></div>
        <button disabled={busy || !test} onClick={sendTest}>Wyślij test</button>
        <button disabled={busy || !rec.length} onClick={sendAll}>Wyślij teraz do wszystkich</button>
      </div>
    </div>
  );
}
