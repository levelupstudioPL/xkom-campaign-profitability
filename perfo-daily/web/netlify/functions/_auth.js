// Wspólne: podpisane ciasteczko sesji (HMAC-SHA256), bez stanu po stronie serwera.
const crypto = require("crypto");

const COOKIE = "perfo_web";
const TTL_S = 12 * 3600;

function secret() {
  const s = process.env.WEB_SECRET || "";
  if (s.length < 32) throw new Error("WEB_SECRET nie jest ustawiony (min. 32 znaki)");
  return s;
}

function sign(payload) {
  return crypto.createHmac("sha256", secret()).update(payload).digest("base64url");
}

function makeToken(now = Date.now()) {
  const exp = Math.floor(now / 1000) + TTL_S;
  const p = `v1.${exp}`;
  return `${p}.${sign(p)}`;
}

function verifyToken(tok, now = Date.now()) {
  if (!tok || typeof tok !== "string") return false;
  const parts = tok.split(".");
  if (parts.length !== 3 || parts[0] !== "v1") return false;
  const p = `${parts[0]}.${parts[1]}`;
  const a = Buffer.from(sign(p));
  const b = Buffer.from(parts[2]);
  if (a.length !== b.length || !crypto.timingSafeEqual(a, b)) return false;
  return Number(parts[1]) > Math.floor(now / 1000);
}

function readCookie(headers) {
  const raw = (headers && (headers.cookie || headers.Cookie)) || "";
  for (const part of raw.split(";")) {
    const [k, ...v] = part.trim().split("=");
    if (k === COOKIE) return v.join("=");
  }
  return null;
}

function passwordOk(given) {
  const expected = process.env.WEB_PASSWORD || "";
  if (expected.length < 12) throw new Error("WEB_PASSWORD nie jest ustawione (min. 12 znaków)");
  const h = (s) => crypto.createHash("sha256").update(String(s)).digest();
  return crypto.timingSafeEqual(h(given || ""), h(expected));
}

function cookieHeader(value, maxAge) {
  return `${COOKIE}=${value}; Path=/; HttpOnly; Secure; SameSite=Strict; Max-Age=${maxAge}`;
}

const SEC_HEADERS = {
  "Cache-Control": "no-store",
  "X-Content-Type-Options": "nosniff",
};

module.exports = { COOKIE, TTL_S, makeToken, verifyToken, readCookie, passwordOk, cookieHeader, SEC_HEADERS };
