(async () => {
  const url = document.getElementById("url");
  const go = document.getElementById("go");
  const err = document.getElementById("err");
  const ver = document.getElementById("ver");
  const msg = new URLSearchParams(location.search).get("msg");
  if (msg) { err.textContent = msg; err.style.display = "block"; }
  try {
    const cfg = await window.perfoDesktop.getConfig();
    if (cfg.serverUrl) url.value = cfg.serverUrl;
    ver.textContent = "Wersja aplikacji " + cfg.version;
  } catch { /* brak mostu */ }
  const connect = async () => {
    go.disabled = true; err.style.display = "none";
    const r = await window.perfoDesktop.setServer(url.value.trim());
    if (!r.ok) { err.textContent = r.error; err.style.display = "block"; go.disabled = false; }
  };
  go.addEventListener("click", connect);
  url.addEventListener("keydown", (e) => { if (e.key === "Enter") connect(); });
})();
