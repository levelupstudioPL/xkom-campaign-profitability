// POST {password} → ciasteczko sesji; DELETE → wylogowanie.
const { makeToken, passwordOk, cookieHeader, TTL_S, SEC_HEADERS } = require("./_auth");

const json = (statusCode, body, extra = {}) => ({
  statusCode, headers: { "Content-Type": "application/json", ...SEC_HEADERS, ...extra }, body: JSON.stringify(body),
});

exports.handler = async (event) => {
  if (event.httpMethod === "DELETE") {
    return json(200, { ok: true }, { "Set-Cookie": cookieHeader("", 0) });
  }
  if (event.httpMethod !== "POST") return json(405, { error: "Metoda niedozwolona" });
  // ta sama domena — odrzuć żądania z obcych stron
  const origin = event.headers.origin || "";
  const host = event.headers.host || "";
  if (origin && host && new URL(origin).host !== host) return json(403, { error: "Niedozwolone źródło" });
  let body = {};
  try { body = JSON.parse(event.body || "{}"); } catch { return json(400, { error: "Zły format" }); }
  let ok = false;
  try { ok = passwordOk(body.password); } catch (e) { return json(500, { error: e.message }); }
  if (!ok) {
    await new Promise((r) => setTimeout(r, 800)); // spowolnienie zgadywania
    return json(401, { error: "Nieprawidłowe hasło" });
  }
  return json(200, { ok: true }, { "Set-Cookie": cookieHeader(makeToken(), TTL_S) });
};
