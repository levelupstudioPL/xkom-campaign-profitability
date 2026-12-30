// Perfo Daily — podgląd web (tylko odczyt). Dane: /api/data (funkcja Netlify, wymaga zalogowania).
"use strict";

const SEV = { critical: "krytyczne", high: "wysokie", medium: "średnie", low: "niskie" };
const CAT = { KOSZT: "Koszt", STRAT: "Strategia", CONT: "Treść", KW: "Słowa kluczowe", LAND: "Landing", FEED: "Feed", TRK: "Tracking", CENA: "Cena", PMAX: "PMax", CHG: "Zmiany" };
const STATUS = { open: "otwarte", done: "zrobione", snoozed: "odłożone", dismissed: "nie dotyczy", expired: "wygasłe" };
const REASONS = { intended: "celowe ustawienie", already_done: "już zrobione", not_worth: "nie warto", blocked: "zablokowane", bad_advice: "złe zalecenie", bad_rule: "reguła się myli", bad_data: "złe dane", other: "inny powód" };
const VERIFY = { improved: "poprawa", no_change: "bez zmian", worse: "pogorszenie", no_data: "brak danych" };

let DATA = null;
let state = { view: "today", account: null, histFilter: "all", open: new Set() };

// ---------- pomocnicze (tylko textContent — nazwy kampanii to dane z zewnątrz)
function h(tag, attrs, ...kids) {
  const el = document.createElement(tag);
  for (const [k, v] of Object.entries(attrs || {})) {
    if (v == null || v === false) continue;
    if (k === "class") el.className = v;
    else if (k.startsWith("on")) el.addEventListener(k.slice(2), v);
    else el.setAttribute(k, v);
  }
  for (const k of kids.flat(Infinity)) {
    if (k == null || k === false) continue;
    el.append(k instanceof Node ? k : document.createTextNode(String(k)));
  }
  return el;
}
const $ = (id) => document.getElementById(id);
const pln = (n) => n == null ? "—" : Number(n).toLocaleString("pl-PL", { maximumFractionDigits: 0 }) + " zł";
const num = (n) => n == null ? "—" : (typeof n === "number" ? (Math.abs(n) < 1 && n !== 0 ? n.toFixed(3) : n.toLocaleString("pl-PL", { maximumFractionDigits: 2 })) : String(n));
const date = (s) => s ? new Date(s).toLocaleDateString("pl-PL", { day: "numeric", month: "short" }) : "—";
const dateTime = (s) => s ? new Date(s).toLocaleString("pl-PL", { day: "numeric", month: "short", hour: "2-digit", minute: "2-digit" }) : "—";
const catOf = (ruleId) => CAT[(ruleId || "").split("-")[1]] || "";
const safeUrl = (u) => (typeof u === "string" && /^https:\/\//.test(u)) ? u : null;

// ---------- logowanie i dane
async function load() {
  const r = await fetch("/api/data", { credentials: "same-origin" });
  if (r.status === 401) return showLogin();
  if (!r.ok) return showLogin("Błąd serwera: " + r.status);
  DATA = await r.json();
  showApp();
}

function showLogin(msg) {
  $("app").classList.add("hidden");
  $("login").classList.remove("hidden");
  const e = $("loginErr");
  e.classList.toggle("hidden", !msg);
  e.textContent = msg || "";
  $("pw").focus();
}

$("loginForm").addEventListener("submit", async (ev) => {
  ev.preventDefault();
  const r = await fetch("/api/login", { method: "POST", headers: { "Content-Type": "application/json" },
    body: JSON.stringify({ password: $("pw").value }), credentials: "same-origin" });
  $("pw").value = "";
  if (!r.ok) {
    const j = await r.json().catch(() => ({}));
    return showLogin(j.error || "Nie udało się zalogować");
  }
  load();
});

$("logout").addEventListener("click", async () => {
  await fetch("/api/login", { method: "DELETE", credentials: "same-origin" });
  DATA = null;
  showLogin();
});

function showApp() {
  $("login").classList.add("hidden");
  $("app").classList.remove("hidden");
  const sel = $("account");
  sel.replaceChildren(...DATA.accounts.map((a) => h("option", { value: a.key }, a.name || a.key)));
  const saved = (() => { try { return localStorage.getItem("perfo.account"); } catch { return null; } })();
  state.account = DATA.accounts.some((a) => a.key === saved) ? saved : (DATA.accounts[0] || {}).key;
  if (state.account) sel.value = state.account;
  $("stamp").textContent = [DATA.generated_at ? "dane z " + dateTime(DATA.generated_at) : "", DATA.version ? "v" + DATA.version : ""].filter(Boolean).join(" · ");
  render();
}

$("account").addEventListener("change", (e) => {
  state.account = e.target.value;
  try { localStorage.setItem("perfo.account", state.account); } catch { /* tryb prywatny */ }
  render();
});

document.querySelectorAll("#views button").forEach((b) => b.addEventListener("click", () => {
  state.view = b.dataset.view;
  document.querySelectorAll("#views button").forEach((x) => x.classList.toggle("active", x === b));
  render();
}));

// ---------- widoki
function render() {
  const v = $("view");
  if (!DATA || !DATA.accounts.length) {
    v.replaceChildren(h("div", { class: "panel empty" }, "Brak danych — serwer Perfo Daily jeszcze nie opublikował podglądu."));
    return;
  }
  const acc = DATA.accounts.find((a) => a.key === state.account) || DATA.accounts[0];
  v.replaceChildren(state.view === "status" ? viewStatus() : state.view === "history" ? viewHistory(acc) : viewToday(acc));
}

function kpi(label, value, cls) { return h("div", { class: "kpi " + (cls || "") }, h("div", { class: "v" }, value), h("div", { class: "l" }, label)); }

function viewToday(acc) {
  const t = acc.today || {};
  const wrap = h("div");
  wrap.append(h("div", { class: "kpis" },
    kpi("lista z dnia", t.run_date ? date(t.run_date) : "—"),
    kpi("otwarte", t.open ?? 0, t.open_critical ? "bad" : ""),
    kpi("krytyczne otwarte", t.open_critical ?? 0, t.open_critical ? "bad" : ""),
    kpi("zrobione", t.done ?? 0, t.done ? "good" : ""),
    kpi("w grze (otwarte)", pln(t.value_open) + "/dzień"),
  ));
  const cards = [...(t.cards || [])].sort((a, b) => (a.status !== "open") - (b.status !== "open") || b.score - a.score);
  if (!cards.length) {
    wrap.append(h("div", { class: "panel empty" }, "Brak kart na liście — świetnie albo dane jeszcze się nie przeliczyły."));
    return wrap;
  }
  cards.forEach((c) => wrap.append(cardEl(c)));
  if (t.more) wrap.append(h("p", { class: "muted small" }, `+ ${t.more} kart poza shortlistą (pełna lista w aplikacji).`));
  return wrap;
}

function cardEl(c) {
  const isOpen = state.open.has(c.id);
  const handled = c.status !== "open";
  const el = h("div", { class: `card ${c.severity} ${handled ? "handled" : ""}` });
  const head = h("div", { class: "head", role: "button", tabindex: "0", "aria-expanded": String(isOpen) },
    h("div", { class: "t" },
      h("div", null,
        h("span", { class: "pill " + c.severity }, SEV[c.severity] || c.severity),
        catOf(c.rule_id) && h("span", { class: "pill" }, catOf(c.rule_id)),
        handled && h("span", { class: "pill " + c.status }, STATUS[c.status] || c.status, c.status_by_name ? " · " + c.status_by_name : ""),
      ),
      h("div", { class: "title" }, c.title),
      h("div", { class: "obj" }, [c.campaign_name, c.object_level !== "campaign" ? c.object_name : null].filter(Boolean).join(" › "), " · ", c.rule_id),
    ),
    h("div", { class: "val" }, h("b", null, pln(c.value_pln) + "/dzień"), h("div", { class: "muted small" }, "pewność " + Math.round((c.confidence || 0) * 100) + "%")),
  );
  const toggle = () => { isOpen ? state.open.delete(c.id) : state.open.add(c.id); render(); };
  head.addEventListener("click", toggle);
  head.addEventListener("keydown", (e) => { if (e.key === "Enter" || e.key === " ") { e.preventDefault(); toggle(); } });
  el.append(head);
  if (isOpen) {
    const a = c.action || {};
    const link = safeUrl(a.deep_link);
    el.append(h("p", null, c.summary));
    el.append(h("div", { class: "body" },
      h("div", null,
        h("h3", null, "Dowód"),
        h("div", { class: "ev" },
          h("span", { class: "h" }, "Metryka"), h("span", { class: "h" }, "Teraz"), h("span", { class: "h" }, "Baseline"),
          (c.evidence || []).map((e) => [h("span", null, e.label), h("span", null, num(e.value)), h("span", { class: "muted" }, num(e.baseline))]),
        ),
        (c.related || []).length ? h("p", { class: "muted small" }, "Powiązane: " + c.related.map((r) => r.rule_id).join(", ")) : null,
      ),
      h("div", null,
        h("h3", null, "Co zrobić"),
        h("ol", { class: "steps" }, (a.steps || []).map((s) => h("li", null, s))),
        (a.copy_items || []).length ? h("div", null, a.copy_items.slice(0, 12).map((x) => h("code", null, x)),
          a.copy_items.length > 12 ? h("span", { class: "muted small" }, `+${a.copy_items.length - 12}`) : null) : null,
        link ? h("p", null, h("a", { href: link, target: "_blank", rel: "noopener noreferrer" }, "Otwórz w Google Ads ↗")) : null,
        c.verify_result ? h("p", { class: "small" }, "Weryfikacja: ", h("b", null, VERIFY[c.verify_result.status] || c.verify_result.status),
          c.verify_result.recovered_pln_per_day ? ` · odzyskane ${pln(c.verify_result.recovered_pln_per_day)}/dzień` : "") : null,
      ),
    ));
  }
  return el;
}

function viewStatus() {
  const rows = DATA.accounts.map((a) => {
    const t = a.today || {}; const v = a.verification || {};
    const handled = (t.done || 0) + (t.snoozed || 0) + (t.dismissed || 0);
    const total = handled + (t.open || 0);
    return h("tr", null,
      h("td", null, h("b", null, a.name || a.key)),
      h("td", null, a.run ? `${date(a.run.date)} · ${a.run.status}` : "—"),
      h("td", { class: "num" }, total ? `${handled}/${total}` : "—"),
      h("td", { class: "num" }, t.open_critical ?? 0),
      h("td", { class: "num" }, pln(t.value_open)),
      h("td", { class: "num" }, v.improved ?? 0),
      h("td", { class: "num" }, v.no_change ?? 0),
      h("td", { class: "num" }, v.pending ?? 0),
      h("td", { class: "num" }, pln(v.recovered_pln_per_day) + "/dzień"),
    );
  });
  return h("div", null,
    h("h2", null, "Status kont"),
    h("table", null,
      h("thead", null, h("tr", null, ["Konto", "Ostatnie przeliczenie", "Obsłużone", "Krytyczne otwarte", "W grze", "Poprawa", "Bez zmian", "Czeka na weryfikację", "Odzyskane"]
        .map((x, i) => h("th", { class: i >= 2 ? "num" : null }, x)))),
      h("tbody", null, rows)),
    h("p", { class: "muted small" }, `Weryfikacja po 7 dniach od oznaczenia „Zrobione”; okno: ostatnie ${DATA.history_days} dni.`),
  );
}

function viewHistory(acc) {
  const all = acc.history || [];
  const f = state.histFilter;
  const list = f === "all" ? all : all.filter((c) => c.status === f);
  const filters = h("div", { class: "filters" }, ["all", "done", "snoozed", "dismissed"].map((k) =>
    h("button", { class: f === k ? "active" : "", onclick: () => { state.histFilter = k; render(); } },
      k === "all" ? `Wszystkie (${all.length})` : `${STATUS[k]} (${all.filter((c) => c.status === k).length})`)));
  if (!list.length) return h("div", null, filters, h("div", { class: "panel empty" }, "Brak obsłużonych kart w tym okresie."));
  return h("div", null, filters, h("table", null,
    h("thead", null, h("tr", null, ["Kiedy", "Karta", "Status", "Kto", "Weryfikacja", "Wartość"].map((x, i) => h("th", { class: i === 5 ? "num" : null }, x)))),
    h("tbody", null, list.map((c) => h("tr", null,
      h("td", null, date(c.status_at || c.run_date)),
      h("td", null, h("div", null, c.title), h("div", { class: "muted small" }, [c.campaign_name, c.rule_id].filter(Boolean).join(" · "))),
      h("td", null, h("span", { class: "pill " + c.status }, STATUS[c.status] || c.status), c.dismiss_reason ? h("div", { class: "muted small" }, REASONS[c.dismiss_reason] || c.dismiss_reason) : null),
      h("td", null, c.status_by_name || "—"),
      h("td", null, c.verify_result ? h("span", { class: "pill " + c.verify_result.status }, VERIFY[c.verify_result.status] || c.verify_result.status)
        : c.status === "done" ? h("span", { class: "muted small" }, c.verify_due ? "od " + date(c.verify_due) : "czeka") : "—"),
      h("td", { class: "num" }, pln(c.value_pln)),
    )))));
}

load();
