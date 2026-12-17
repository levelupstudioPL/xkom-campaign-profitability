import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type Brief, type User } from "../api";

// P1-6: poranny skrót na zakładce „Dziś”.
export default function BriefPanel({ user }: { user: User }) {
  const [b, setB] = useState<Brief | null>(null);
  const [open, setOpen] = useState(() => { try { return localStorage.getItem("perfo.briefOpen") !== "0"; } catch { return true; } });
  const [busy, setBusy] = useState(false);
  const [err, setErr] = useState<string | null>(null);
  const manager = user.role === "lead" || user.role === "admin";
  const load = useCallback(async () => { try { setB((await api.briefLatest()).brief); } catch { /* brak */ } }, []);
  useEffect(() => { load(); }, [load]);
  const toggle = () => { setOpen(!open); try { localStorage.setItem("perfo.briefOpen", open ? "0" : "1"); } catch { /* */ } };
  const regen = async () => {
    setBusy(true); setErr(null);
    try { setB((await api.briefGenerate()).brief); } catch (e) { setErr(e instanceof ApiError ? e.message : "Błąd"); }
    finally { setBusy(false); }
  };
  if (!b && !manager) return null;
  return (
    <div className="panel brief" style={{ marginBottom: 12 }}>
      <div className="row" style={{ justifyContent: "space-between", alignItems: "center" }}>
        <h2 style={{ margin: 0, cursor: "pointer" }} onClick={toggle}>{open ? "▾" : "▸"} Skrót dnia{b ? ` · ${b.date}` : ""}</h2>
        <span className="muted small">{b ? (b.source === "claude" ? "podsumowanie: Claude" : "podsumowanie automatyczne") : ""}
          {b?.sent_at ? ` · wysłano do ${b.sent_to.length} os.` : ""}
          {manager && <> · <button className="link" disabled={busy} onClick={regen}>{busy ? "generuję…" : "odśwież"}</button></>}</span>
      </div>
      {err && <div className="error">{err}</div>}
      {open && (b ? <div style={{ marginTop: 8 }}>{b.text.split("\n").filter((x) => x.trim()).map((p, i) => <p key={i} style={{ margin: "0 0 6px" }}>{p}</p>)}</div>
        : <p className="muted small">Skrót powstaje codziennie po porannym przeliczeniu. Możesz wygenerować go teraz.</p>)}
    </div>
  );
}
