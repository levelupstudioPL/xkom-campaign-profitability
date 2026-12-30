// Klient API: cookie sesji (httpOnly) + nagłówek X-CSRF-Token dla żądań modyfikujących.

export type User = {
  id: string; email: string; name: string; role: "specialist" | "lead" | "admin";
  accounts: string[]; must_change_password: boolean; csrf_token?: string | null;
};
export type Evidence = { label: string; value: string; baseline?: string | null; source?: string; raw?: number | null };
export type Card = {
  id: string; run_date: string; account: string; rule_id: string; rule_name?: string | null; category: string;
  severity: "low" | "medium" | "high" | "critical"; object_level: string; object_id: string; object_name: string;
  campaign_id?: string | null; campaign_name?: string | null; title: string; summary: string; evidence: Evidence[];
  action: { steps: string[]; deep_link?: string | null; copy_items: string[]; llm_suggest?: string | null;
    verify?: { metric: string; direction: string; before: number | null; after_days: number } };
  related: { rule_id: string; title: string; value_pln: number }[];
  value_pln: number; confidence: number; urgency: number; novelty: number; score: number; on_shortlist: boolean;
  status: "open" | "done" | "snoozed" | "dismissed" | "expired"; status_by?: string | null; status_by_name?: string | null;
  status_at?: string | null; snooze_until?: string | null; dismiss_reason?: string | null; comment?: string | null;
  verify_due?: string | null; verify_result?: Record<string, any> | null;
};
export type Summary = {
  cost: number; revenue: number; purchases: number; roas: number | null; target_roas: number | null;
  open_by_severity: Record<string, number>; value_open: number; open: number; done: number;
};
export type Account = {
  key: string; name: string; currency: string; customer_id?: string | null; target_roas: number; target_cpa: number;
  monthly_budget: number; last_run?: { date: string; status: string; cards: number; finished_at?: string; log: string[] } | null;
};
export type Rule = {
  id: string; name: string; category: string; level: string; severity: string; enabled: boolean;
  params: Record<string, number>; condition: string; note?: string | null; window_days: number; cooldown_days: number;
  verify_after_days: number;
  stats: { cards: number; done: number; dismissed: number; avg_value: number; dismiss_rate: number; flagged: boolean };
};

export type Brief = {
  id: string; date: string; created_at: string; source: "claude" | "template"; text: string;
  data: { accounts: { key: string; name: string; open: number; critical_open: number; value_open: number;
    cards: { id: string; title: string; severity: string; value_pln: number; campaign: string | null; status: string }[] }[] };
  sent_to: string[]; sent_at: string | null; send_error: string | null;
};
export type Recipient = { id: number; email: string; name: string | null; accounts: string[]; active: boolean };
export type Health = {
  alert: "error" | "warning" | null; reason: string | null; cycle_id: string | null;
  last: { started_at: string; finished_at: string | null; status: string; problems: string[]; details: Record<string, any> } | null;
  last_ok_at: string | null; demo_accounts: string[];
};
export type CalibrationHints = {
  period: { from: string; to: string; promo_days_excluded: number } | null;
  totals: { cost: number; conv_value: number; conversions: number; roas: number | null; cpa: number | null } | null;
  categories: { category: string; cost: number; roas: number | null; margin: number | null; break_even_roas: number | null }[];
};
export type RuleStat = {
  rule_id: string; name: string; shown: number; done: number; snoozed: number; dismissed: number; open: number; expired: number;
  reasons: Record<string, number>; improved: number; no_change: number; worse: number; value_done: number;
  precision: number | null; hit_rate: number | null; flag: string | null;
};

let csrf: string | null = null;
export function setCsrf(t?: string | null) { csrf = t ?? null; }

export type CloudRun = { id: number; status: string; conclusion: string | null; event: string; started_at: string | null; updated_at: string; url: string };
export type FeedbackItem = {
  id: string; created_at: string; kind: string; rating: number | null; text: string; account: string | null; version: string;
  status: string; reply: string | null; reply_at: string | null; reply_by_name: string | null; user_name: string; mine: boolean;
};
export type FeedbackList = { items: FeedbackItem[]; can_manage: boolean; new: number; avg_rating: number | null; ratings: number };
export type Dismissals = { days: number; total: number; counts: Record<string, number>; cards: {
  id: string; account: string; rule_id: string; title: string; campaign_name: string | null; reason: string | null; comment: string | null; by: string; at: string | null }[] };
export type StateDb = { configured: boolean; host?: string; ok?: boolean; error?: string; size_mb?: number };
export type CloudReport = { run_id: string | null; version: string; status: string; problems: string[]; finished_at: string | null;
  cards: Record<string, number | null>; mail: { sent: number; errors: number } | null };
export type CloudStatus = { configured: boolean; repo?: string; runs?: CloudRun[]; report?: CloudReport | null; actions_url?: string; error?: string };

export class ApiError extends Error {
  constructor(public status: number, message: string) { super(message); }
}

async function call<T>(method: string, path: string, body?: unknown, form?: FormData): Promise<T> {
  const headers: Record<string, string> = {};
  if (body !== undefined) headers["Content-Type"] = "application/json";
  if (method !== "GET" && csrf) headers["X-CSRF-Token"] = csrf;
  const res = await fetch(path, {
    method, headers, credentials: "include",
    body: form ?? (body !== undefined ? JSON.stringify(body) : undefined),
  });
  if (res.status === 204) return undefined as T;
  const text = await res.text();
  let data: any = null;
  try { data = text ? JSON.parse(text) : null; } catch { data = { detail: text }; }
  if (!res.ok) {
    const detail = typeof data?.detail === "string" ? data.detail
      : Array.isArray(data?.detail) ? data.detail.map((d: any) => d.msg).join("; ") : `Błąd ${res.status}`;
    throw new ApiError(res.status, detail);
  }
  return data as T;
}

export const api = {
  login: (email: string, password: string) => call<User>("POST", "/api/auth/login", { email, password }),
  logout: () => call<void>("POST", "/api/auth/logout"),
  me: () => call<User>("GET", "/api/auth/me"),
  changePassword: (current_password: string, new_password: string) =>
    call<User>("POST", "/api/auth/change-password", { current_password, new_password }),
  accounts: () => call<Account[]>("GET", "/api/accounts"),
  today: (account: string, all = false) =>
    call<{ run_date: string | null; summary: Summary | null; cards: Card[]; more: number }>(
      "GET", `/api/cards/today?account=${encodeURIComponent(account)}${all ? "&all=true" : ""}`),
  setStatus: (id: string, body: { status: string; snooze_days?: number; dismiss_reason?: string; comment?: string; mute_forever?: boolean }) =>
    call<Card>("POST", `/api/cards/${id}/status`, body),
  history: (account: string, days = 30, mine = false) =>
    call<{ cards: Card[]; recovered_pln_per_day: number; counts: Record<string, number> }>(
      "GET", `/api/history?account=${encodeURIComponent(account)}&days=${days}${mine ? "&mine=true" : ""}`),
  rules: (account: string) => call<Rule[]>("GET", `/api/rules?account=${encodeURIComponent(account)}`),
  setRule: (id: string, account: string, body: { enabled?: boolean; params?: Record<string, number> }) =>
    call<unknown>("PATCH", `/api/rules/${id}?account=${encodeURIComponent(account)}`, body),
  runPipeline: (account: string, dry_run = false) => call<any>("POST", "/api/pipeline/run", { account, dry_run }),
  imports: (account: string) => call<any[]>("GET", `/api/imports?account=${encodeURIComponent(account)}`),
  sources: () => call<{ source: string; required_columns: string[] }[]>("GET", "/api/imports/sources"),
  uploadCsv: (account: string, source: string, file: File) => {
    const fd = new FormData();
    fd.append("account", account); fd.append("source", source); fd.append("file", file);
    return call<any>("POST", "/api/imports/csv", undefined, fd);
  },
  seedDemo: () => call<any>("POST", "/api/imports/demo"),
  connectors: (account: string) => call<{ ads_configured: boolean; ga4_configured: boolean; customer_id?: string | null; ga4_property?: string | null; lookback_days: number }>("GET", `/api/imports/connectors?account=${encodeURIComponent(account)}`),
  connectorsCheck: (account: string) => call<{ lines: string[] }>("POST", `/api/imports/connectors/check?account=${encodeURIComponent(account)}`),
  sync: (account: string, days?: number) => call<{ results: any[] }>("POST", `/api/imports/sync?account=${encodeURIComponent(account)}${days ? `&days=${days}` : ""}`),
  suggest: (id: string, kind: "rsa_headlines" | "negatives" | "explain") => call<{ kind: string; text: string; data?: any; model: string }>("POST", `/api/cards/${id}/suggest?kind=${kind}`),
  ask: (id: string, question: string) => call<{ text: string }>("POST", `/api/cards/${id}/ask`, { question }),
  googleStatus: () => call<{ client_configured: boolean; connected: boolean; email?: string | null; connected_at?: string | null; can_edit: boolean; claude_configured: boolean; web_configured?: boolean; merchant_scope?: boolean; secrets_storage?: string; predykcja_configured?: boolean; predykcja_last?: Record<string, any>; settings: Record<string, string> }>("GET", "/api/google/status"),
  googleSettings: (body: Record<string, string>) => call<any>("PATCH", "/api/google/settings", body),
  predykcjaPublish: (od?: string) => call<{ started: boolean }>("POST", "/api/google/predykcja/publish", { od: od || null }),
  webPublish: () => call<{ ok: boolean; commit?: string; bytes: number; web_url?: string }>("POST", "/api/google/web/publish"),
  googleAuth: () => call<{ auth_url: string; redirect_uri: string }>("POST", "/api/google/auth"),
  googleDisconnect: () => call<any>("POST", "/api/google/disconnect"),
  resetRequest: () => call<{ reset_url: string }>("POST", "/api/setup/reset-request"),
  resetInfo: (token: string) => call<{ users: { email: string; name: string; role: string }[] }>("GET", `/api/setup/reset/${encodeURIComponent(token)}`),
  resetPassword: (body: { token: string; email: string; new_password: string }) => call<User>("POST", "/api/setup/reset", body),
  updateCheck: (force = false) => call<{ current: string; latest: string | null; available: boolean; page: string; notes?: string; error?: string; installed?: boolean; platform?: string; can_apply?: boolean; state?: { status: string; detail: string } }>("GET", `/api/update/check${force ? "?force=true" : ""}`),
  updateApply: () => call<{ state: { status: string; detail: string } }>("POST", "/api/update/apply"),
  setupStatus: () => call<{ needs_setup: boolean; installed: boolean; data_dir: string; version: string }>("GET", "/api/setup/status"),
  setupAdmin: (body: { email: string; name: string; password: string; demo_data: boolean }) => call<User>("POST", "/api/setup/admin", body),
  status: (days = 7) => call<any>("GET", `/api/status?days=${days}`),
  accountConfig: (key: string) => call<any>("GET", `/api/rules/account/${encodeURIComponent(key)}`),
  updateAccount: (key: string, body: Record<string, unknown>) => call<any>("PATCH", `/api/rules/account/${encodeURIComponent(key)}`, body),
  calibrationHints: (key: string) => call<CalibrationHints>("GET", `/api/rules/account/${encodeURIComponent(key)}/hints`),
  health: () => call<Health>("GET", "/api/admin/health"),
  backups: () => call<{ backups: { name: string; bytes: number; created_at: string }[]; dir: string; copy_dir: string | null }>("GET", "/api/admin/backups"),
  feedback: () => call<FeedbackList>("GET", "/api/feedback"),
  feedbackCount: () => call<{ new: number }>("GET", "/api/feedback/new-count"),
  feedbackSend: (body: { kind: string; text: string; rating?: number; account?: string }) => call<FeedbackItem>("POST", "/api/feedback", body),
  feedbackUpdate: (id: string, body: { status?: string; reply?: string }) => call<FeedbackItem>("PATCH", `/api/feedback/${id}`, body),
  dismissals: (days: number) => call<Dismissals>("GET", `/api/feedback/dismissals?days=${days}`),
  stateDb: () => call<StateDb>("GET", "/api/admin/state-db"),
  stateDbConnect: (url: string) => call<{ copied: Record<string, number>; used_existing: boolean; cloud: string | null }>("POST", "/api/admin/state-db", { url }),
  cloudStatus: () => call<CloudStatus>("GET", "/api/admin/cloud/status"),
  cloudSetup: (body: { repo: string; token?: string; first_days?: string | null }) =>
    call<{ repo: string; started: boolean; actions_url: string }>("POST", "/api/admin/cloud/setup", body),
  backupNow: () => call<{ name: string; bytes: number; copy: string | null }>("POST", "/api/admin/backups"),
  removeDemo: (account: string) => call<{ removed: Record<string, number>; recalculated: { status: string; cards: number } | null }>("DELETE", `/api/admin/demo?account=${encodeURIComponent(account)}`),
  pricesSync: (account: string) => call<{ rows: number; generated_at?: string; stale?: boolean; note?: string }>("POST", `/api/admin/prices/sync?account=${encodeURIComponent(account)}`),
  pricesStatus: (account: string) => call<{ configured: boolean; enabled_for_account: boolean; products: number; pricier_than_5pct: number; generated_at: string | null }>("GET", `/api/admin/prices/status?account=${encodeURIComponent(account)}`),
  briefLatest: () => call<{ brief: Brief | null; smtp_configured: boolean }>("GET", "/api/brief/latest"),
  briefGenerate: () => call<{ brief: Brief }>("POST", "/api/brief/generate"),
  briefSend: (test_email?: string) => call<{ sent: string[]; errors: string[] }>("POST", "/api/brief/send", { test_email: test_email || null }),
  recipients: () => call<Recipient[]>("GET", "/api/brief/recipients"),
  addRecipient: (body: { email: string; name?: string; accounts: string[] }) => call<Recipient>("POST", "/api/brief/recipients", body),
  removeRecipient: (id: number) => call<{ ok: boolean }>("DELETE", `/api/brief/recipients/${id}`),
  merchantStatus: (account: string) => call<{ merchant_id: string | null; products: number; disapproved: number; out_of_stock: number; fetched_at: string | null; scope_granted: boolean }>("GET", `/api/admin/merchant/status?account=${encodeURIComponent(account)}`),
  merchantSync: (account: string) => call<{ rows: number; disapproved: number; out_of_stock: number }>("POST", `/api/admin/merchant/sync?account=${encodeURIComponent(account)}`),
  ruleStats: (account: string, days = 60) => call<{ rules: RuleStat[] }>("GET", `/api/admin/rule-stats?account=${encodeURIComponent(account)}&days=${days}`),
  users: () => call<User[]>("GET", "/api/auth/users"),
  createUser: (body: { email: string; name: string; password: string; role: string; accounts: string[] }) =>
    call<User>("POST", "/api/auth/users", body),
};

export const pln = (v: number | null | undefined) =>
  v == null ? "—" : `${Math.round(v).toLocaleString("pl-PL")} zł`;
export const num = (v: number | null | undefined, d = 1) =>
  v == null ? "—" : v.toLocaleString("pl-PL", { maximumFractionDigits: d });

/** Data i godzina z serwera po polsku. SQLite oddaje czas UTC bez strefy — bez dopisania „Z” pokazywał się godzinę wcześniej. */
export const dateTime = (v: string) =>
  new Date(/T.*(Z|[+-]\d\d:?\d\d)$/.test(v) ? v : v + "Z").toLocaleString("pl-PL");
