// GET → export.json (dane z serwera Perfo Daily), tylko z ważnym ciasteczkiem sesji.
const { readCookie, verifyToken, SEC_HEADERS } = require("./_auth");
// JSON wbudowywany przy deployu (każdy push danych = nowy deploy) — leży poza katalogiem publicznym
const data = require("../../data/export.json");

exports.handler = async (event) => {
  let ok = false;
  try { ok = verifyToken(readCookie(event.headers)); } catch (e) {
    return { statusCode: 500, headers: SEC_HEADERS, body: JSON.stringify({ error: e.message }) };
  }
  if (!ok) return { statusCode: 401, headers: { "Content-Type": "application/json", ...SEC_HEADERS }, body: '{"error":"Zaloguj się"}' };
  return { statusCode: 200, headers: { "Content-Type": "application/json", ...SEC_HEADERS }, body: JSON.stringify(data) };
};
