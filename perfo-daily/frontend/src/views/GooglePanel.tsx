import { useCallback, useEffect, useState } from "react";
import { api, ApiError, type User } from "../api";

type GStatus = { client_configured: boolean; connected: boolean; email?: string | null; connected_at?: string | null; can_edit: boolean; claude_configured: boolean; web_configured?: boolean; merchant_scope?: boolean; secrets_storage?: string; predykcja_configured?: boolean; predykcja_last?: Record<string, any>; settings: Record<string, string> };

export default function GooglePanel({ user, onChanged }: { user: User; onChanged: () => void }) {
  const [st, setSt] = useState<GStatus | null>(null);
  const [predOd, setPredOd] = useState("");
  const [form, setForm] = useState({ google_oauth_client_id: "", google_oauth_client_secret: "", google_ads_developer_token: "", google_ads_login_customer_id: "", anthropic_api_key: "", anthropic_model: "", github_web_repo: "", github_web_token: "", github_web_branch: "", web_url: "", predykcja_repo: "", predykcja_token: "", predykcja_branch: "" });
  const [msg, setMsg] = useState<{ ok?: string; err?: string }>({});
  const [busy, setBusy] = useState(false);
  const [authUrl, setAuthUrl] = useState<string | null>(null);

  const load = useCallback(async () => {
    try {
      const s = await api.googleStatus(); setSt(s);
      setForm((f) => ({ ...f, google_oauth_client_id: s.settings.google_oauth_client_id || "", google_ads_login_customer_id: s.settings.google_ads_login_customer_id || "", anthropic_model: s.settings.anthropic_model || "", github_web_repo: s.settings.github_web_repo || "", github_web_branch: s.settings.github_web_branch || "", web_url: s.settings.web_url || "", predykcja_repo: s.settings.predykcja_repo || "", predykcja_branch: s.settings.predykcja_branch || "" }));
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
  }, []);
  useEffect(() => { load(); }, [load]);
  useEffect(() => {
    if (!authUrl) return;
    const t = setInterval(async () => { const s = await api.googleStatus(); if (s.connected) { setAuthUrl(null); setSt(s); setMsg({ ok: `Połączono konto ${s.email || ""}.` }); onChanged(); } }, 3000);
    return () => clearInterval(t);
  }, [authUrl, onChanged]);

  const save = async () => {
    setBusy(true); setMsg({});
    try {
      const body: Record<string, string> = {};
      for (const [k, v] of Object.entries(form)) if (v) body[k] = v;
      setSt(await api.googleSettings(body)); setForm((f) => ({ ...f, google_oauth_client_secret: "", google_ads_developer_token: "", anthropic_api_key: "", github_web_token: "", predykcja_token: "" }));
      setMsg({ ok: "Zapisano ustawienia Google." });
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const connect = async () => {
    setBusy(true); setMsg({});
    try {
      const r = await api.googleAuth(); setAuthUrl(r.auth_url);
      if (window.perfoDesktop) window.perfoDesktop.openExternal(r.auth_url); else window.open(r.auth_url, "_blank", "noopener");
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const disconnect = async () => {
    setBusy(true);
    try { await api.googleDisconnect(); await load(); setMsg({ ok: "Rozłączono konto Google." }); onChanged(); }
    catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const publishWeb = async () => {
    setBusy(true); setMsg({});
    try {
      const r = await api.webPublish();
      setMsg({ ok: `Opublikowano podgląd (${Math.round(r.bytes / 1024)} kB, commit ${(r.commit || "").slice(0, 7)}). Netlify odświeży stronę w ~1 min.` });
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  const publishPred = async () => {
    setBusy(true); setMsg({});
    try {
      await api.predykcjaPublish(predOd || undefined);
      setMsg({ ok: predOd ? `Eksport ruchu od ${predOd} ruszył w tle — historia może potrwać kilka minut. Wynik pojawi się poniżej.` : "Eksport ruchu ruszył w tle." });
      const t = setInterval(async () => { const s = await api.googleStatus(); setSt(s); if (s.predykcja_last?.status !== "trwa") clearInterval(t); }, 5000);
    } catch (e) { setMsg({ err: e instanceof ApiError ? e.message : "Błąd" }); }
    finally { setBusy(false); }
  };
  if (!st) return null;
  const pl = st.predykcja_last || {};

  return (
    <div className="panel" style={{ marginBottom: 12 }}>
      <h2>Połączenie z Google (GA4 + Google Ads)</h2>
      {msg.err && <div className="error">{msg.err}</div>}
      {msg.ok && <div className="ok">{msg.ok}</div>}
      {st.connected && st.merchant_scope === false && (
        <div className="warn">Nowa wersja korzysta też z Merchant Center. Kliknij <b>Rozłącz konto Google</b>, a potem <b>Połącz konto Google</b> i zaakceptuj dodatkowe uprawnienie (tylko odczyt).</div>
      )}
      <p className="small">
        Konto Google: {st.connected ? <><b style={{ color: "var(--good)" }}>połączone</b> {st.email ? `(${st.email})` : ""}{st.connected_at ? ` · ${new Date(st.connected_at).toLocaleString("pl-PL")}` : ""}</> : <b style={{ color: "var(--critical)" }}>niepołączone</b>}
        &nbsp;·&nbsp; klient OAuth: {st.client_configured ? "skonfigurowany" : <span style={{ color: "var(--critical)" }}>brak</span>}
        &nbsp;·&nbsp; Google Ads: dostęp przez projekt Google Cloud (developer token nie jest już wymagany)
      </p>
      <div className="row">
        {(user.role === "lead" || user.role === "admin") && (
          st.connected
            ? <button disabled={busy || user.role !== "admin"} onClick={disconnect}>Rozłącz konto Google</button>
            : <button className="primary" disabled={busy || !st.client_configured} onClick={connect}>Połącz konto Google</button>
        )}
        {authUrl && <span className="muted small">Otworzyłem stronę logowania Google w przeglądarce — zaloguj się kontem z dostępem do GA4 x-kom i Neonet. Jeśli nic się nie otworzyło: <a href={authUrl} target="_blank" rel="noopener">kliknij tutaj</a>.</span>}
      </div>
      {st.can_edit && (
        <details style={{ marginTop: 12 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Ustawienia Google (admin): klient OAuth i MCC</summary>
          <p className="muted small">Klient OAuth typu „Aplikacja komputerowa” z Google Cloud (APIs &amp; Services → Credentials), w projekcie z włączonymi Google Analytics Data API i Google Ads API. Dla Google Ads projekt musi mieć dostęp Explorer lub Basic (Google Cloud → Google Ads API → Overview). MCC wpisz, jeśli do kont x-kom/Neonet masz dostęp przez konto menedżera. Developer token jest opcjonalny (Google wycofał go we wrześniu 2026). Hasła i klucze przechowywane są w: {st.secrets_storage || "pliku .env w katalogu danych"}.</p>
          <div className="row">
            <div className="field" style={{ width: 360 }}><label>OAuth Client ID</label><input value={form.google_oauth_client_id} onChange={(e) => setForm({ ...form, google_oauth_client_id: e.target.value })} placeholder="xxxx.apps.googleusercontent.com" /></div>
            <div className="field" style={{ width: 260 }}><label>OAuth Client Secret {st.settings.google_oauth_client_secret ? `(zapisany ${st.settings.google_oauth_client_secret})` : ""}</label><input type="password" value={form.google_oauth_client_secret} onChange={(e) => setForm({ ...form, google_oauth_client_secret: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
            <div className="field" style={{ width: 260 }}><label>Developer token (opcjonalny) {st.settings.google_ads_developer_token ? `(zapisany ${st.settings.google_ads_developer_token})` : ""}</label><input type="password" value={form.google_ads_developer_token} onChange={(e) => setForm({ ...form, google_ads_developer_token: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
            <div className="field" style={{ width: 200 }}><label>MCC (login customer ID)</label><input value={form.google_ads_login_customer_id} onChange={(e) => setForm({ ...form, google_ads_login_customer_id: e.target.value })} placeholder="1234567890" /></div>
          </div>
          <button className="primary" disabled={busy} onClick={save}>Zapisz ustawienia Google</button>
        </details>
      )}
      {st.can_edit && (
        <details style={{ marginTop: 12 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Ustawienia Claude (admin): klucz API Anthropic — propozycje nagłówków, wykluczeń i odpowiedzi „dlaczego?” na kartach</summary>
          <p className="muted small">Klucz z console.anthropic.com → API Keys. Claude dostaje wyłącznie zagregowane metryki karty (bez danych osobowych); nie zmienia kampanii i nie decyduje, co jest problemem. Status: <b>{st.claude_configured ? "skonfigurowany" : "brak klucza"}</b>.</p>
          <div className="row">
            <div className="field" style={{ width: 360 }}><label>ANTHROPIC_API_KEY {st.settings.anthropic_api_key ? `(zapisany ${st.settings.anthropic_api_key})` : ""}</label><input type="password" value={form.anthropic_api_key} onChange={(e) => setForm({ ...form, anthropic_api_key: e.target.value })} placeholder="sk-ant-…" /></div>
            <div className="field" style={{ width: 220 }}><label>Model</label><input value={form.anthropic_model} onChange={(e) => setForm({ ...form, anthropic_model: e.target.value })} placeholder="claude-sonnet-5-5" /></div>
          </div>
          <button className="primary" disabled={busy} onClick={save}>Zapisz ustawienia Claude</button>
        </details>
      )}
      {(user.role === "lead" || user.role === "admin") && (
        <details style={{ marginTop: 12 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Podgląd web (Netlify): lista dnia, status i historia w przeglądarce — {st.web_configured ? <b>włączony</b> : "wyłączony"}</summary>
          <p className="muted small">Po porannym przeliczeniu serwer wypycha plik danych do repo na GitHubie, a Netlify publikuje stronę chronioną hasłem zespołu (tylko do odczytu). Token: GitHub → Settings → Developer settings → Personal access tokens, z prawem zapisu do repo.{st.settings.web_url ? <> Strona: <a href={st.settings.web_url} target="_blank" rel="noopener">{st.settings.web_url}</a></> : null}</p>
          {st.can_edit && (
            <>
              <div className="row">
                <div className="field" style={{ width: 320 }}><label>Repo (właściciel/nazwa)</label><input value={form.github_web_repo} onChange={(e) => setForm({ ...form, github_web_repo: e.target.value })} placeholder="levelupstudioPL/xkom-campaign-profitability" /></div>
                <div className="field" style={{ width: 260 }}><label>Token GitHub {st.settings.github_web_token ? `(zapisany ${st.settings.github_web_token})` : ""}</label><input type="password" value={form.github_web_token} onChange={(e) => setForm({ ...form, github_web_token: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
                <div className="field" style={{ width: 120 }}><label>Gałąź</label><input value={form.github_web_branch} onChange={(e) => setForm({ ...form, github_web_branch: e.target.value })} placeholder="main" /></div>
                <div className="field" style={{ width: 300 }}><label>Adres strony</label><input value={form.web_url} onChange={(e) => setForm({ ...form, web_url: e.target.value })} placeholder="https://….netlify.app" /></div>
              </div>
              <button disabled={busy} onClick={save}>Zapisz ustawienia podglądu</button>{" "}
            </>
          )}
          <button className="primary" disabled={busy || !st.web_configured} onClick={publishWeb}>Publikuj teraz</button>
        </details>
      )}
      {(user.role === "lead" || user.role === "admin") && (
        <details style={{ marginTop: 12 }}>
          <summary className="small" style={{ cursor: "pointer" }}>Predykcja zakupów: ruch Apple z GA4 i Google Ads — {st.predykcja_configured ? <b>włączony</b> : "wyłączony"}</summary>
          <p className="muted small">Po porannym cyklu serwer liczy agregat ruchu produktów Apple (wyświetlenia kart produktu i zakupy z GA4, Shopping/PMax i wyszukiwane hasła z Google Ads) i wypycha go jako <code>predykcja/dane/ruch.json</code> do repo aplikacji predykcji. Do repo trafia tylko suma dzień × konto × linia produktu. Historię premier (np. od 2025-08-01) uzupełnij raz przyciskiem poniżej.</p>
          {st.can_edit && (
            <>
              <div className="row">
                <div className="field" style={{ width: 320 }}><label>Repo predykcji (właściciel/nazwa)</label><input value={form.predykcja_repo} onChange={(e) => setForm({ ...form, predykcja_repo: e.target.value })} placeholder="levelupstudioPL/xkom-price-monitor" /></div>
                <div className="field" style={{ width: 260 }}><label>Token GitHub {st.settings.predykcja_token ? `(zapisany ${st.settings.predykcja_token})` : "(puste = token podglądu web)"}</label><input type="password" value={form.predykcja_token} onChange={(e) => setForm({ ...form, predykcja_token: e.target.value })} placeholder="zostaw puste, by nie zmieniać" /></div>
                <div className="field" style={{ width: 120 }}><label>Gałąź</label><input value={form.predykcja_branch} onChange={(e) => setForm({ ...form, predykcja_branch: e.target.value })} placeholder="main" /></div>
              </div>
              <button disabled={busy} onClick={save}>Zapisz ustawienia predykcji</button>{" "}
            </>
          )}
          <div className="row" style={{ marginTop: 8, alignItems: "flex-end" }}>
            <div className="field" style={{ width: 170 }}><label>Historia od (opcjonalnie)</label><input type="date" value={predOd} onChange={(e) => setPredOd(e.target.value)} /></div>
            <button className="primary" disabled={busy || !st.predykcja_configured || pl.status === "trwa"} onClick={publishPred}>{predOd ? "Pobierz historię i wyślij" : "Wyślij ruch teraz"}</button>
          </div>
          {pl.status && <p className="small muted">Ostatni eksport: <b>{pl.status}</b>{pl.od ? ` (od ${pl.od})` : ""}{pl.linie != null ? ` · ${pl.linie} linii · commit ${(pl.commit || "").slice(0, 7)}` : ""}{pl.blad ? ` · ${pl.blad}` : ""}{pl.koniec ? ` · ${pl.koniec}` : ""}</p>}
        </details>
      )}
    </div>
  );
}
