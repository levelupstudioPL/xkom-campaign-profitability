// Perfo Daily — klient desktopowy.
// Cienki klient: okno Electrona ładuje interfejs Perfo Daily bezpośrednio z serwera (ten sam kod co web),
// więc logowanie, sesja (cookie httpOnly), CSRF i statusy kart działają identycznie jak w przeglądarce,
// a aktualizacja frontendu na serwerze nie wymaga nowej wersji instalatora.
// Aplikacja dodaje: ikonę w zasobniku, powiadomienia systemowe o nowej liście / kartach krytycznych,
// licznik otwartych kart, autostart i pamiętanie adresu serwera.
"use strict";
const { app, BrowserWindow, Tray, Menu, Notification, ipcMain, shell, nativeImage, session, dialog } = require("electron");
const { autoUpdater } = require("electron-updater");
const path = require("node:path");
const fs = require("node:fs");

const CONFIG_PATH = () => path.join(app.getPath("userData"), "config.json");
let win = null;
let tray = null;
let config = { serverUrl: "", minimizeToTray: true, openAtLogin: false };
let quitting = false;
let updateState = { status: "idle", version: null, url: null };   // idle | available | downloaded | error
const RELEASES_URL = "https://github.com/levelupstudioPL/performance-app-public/releases/latest";

// ------------------------------------------------------------------ konfiguracja
function loadConfig() {
  // 1) konfiguracja użytkownika; 2) default-config.json obok exe (zapisuje instalator, gdy serwer jest na tym komputerze)
  try { config = { ...config, ...JSON.parse(fs.readFileSync(CONFIG_PATH(), "utf8")) }; return; } catch { /* pierwsze uruchomienie */ }
  for (const dir of [path.dirname(process.execPath), process.resourcesPath]) {
    try {
      const def = path.join(dir, "default-config.json");
      config = { ...config, ...JSON.parse(fs.readFileSync(def, "utf8")) };
      saveConfig();
      return;
    } catch { /* brak domyślnej konfiguracji w tym miejscu */ }
  }
}
function saveConfig() {
  fs.mkdirSync(path.dirname(CONFIG_PATH()), { recursive: true });
  fs.writeFileSync(CONFIG_PATH(), JSON.stringify(config, null, 2));
}
function serverOrigin() {
  try { return new URL(config.serverUrl).origin; } catch { return null; }
}
function isAllowedServer(url) {
  // https zawsze; http tylko do localhost / sieci prywatnej (serwer x-kom w LAN / VPN)
  try {
    const u = new URL(url);
    if (u.protocol === "https:") return true;
    if (u.protocol !== "http:") return false;
    const h = u.hostname;
    return h === "localhost" || h === "127.0.0.1" || /^10\./.test(h) || /^192\.168\./.test(h) || /^172\.(1[6-9]|2\d|3[01])\./.test(h) || h.endsWith(".local") || h.endsWith(".lan") || !h.includes(".");
  } catch { return false; }
}

// ------------------------------------------------------------------ okno
function createWindow() {
  win = new BrowserWindow({
    width: 1180, height: 860, minWidth: 800, minHeight: 600,
    title: "Perfo Daily",
    icon: path.join(__dirname, "..", "build", process.platform === "win32" ? "icon.ico" : "icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      additionalArguments: ["--perfo-version=" + app.getVersion()],
      contextIsolation: true,
      nodeIntegration: false,
      sandbox: true,
      webSecurity: true,
      spellcheck: false,
    },
  });
  win.on("close", (e) => {
    if (!quitting && config.minimizeToTray) { e.preventDefault(); win.hide(); }
  });
  // nawigacja tylko w obrębie serwera; linki zewnętrzne (Google Ads) w domyślnej przeglądarce
  win.webContents.on("will-navigate", (e, url) => {
    const origin = serverOrigin();
    if (!url.startsWith("file://") && (!origin || !url.startsWith(origin))) { e.preventDefault(); shell.openExternal(url); }
  });
  win.webContents.setWindowOpenHandler(({ url }) => { shell.openExternal(url); return { action: "deny" }; });
  loadEntry();
}

function loadEntry() {
  if (config.serverUrl && isAllowedServer(config.serverUrl)) {
    win.loadURL(config.serverUrl.replace(/\/+$/, "") + "/").catch(() => showConnect("Nie udało się połączyć z serwerem."));
  } else {
    showConnect();
  }
}

function showConnect(message) {
  const q = message ? `?msg=${encodeURIComponent(message)}` : "";
  win.loadFile(path.join(__dirname, "connect.html"), { search: q.slice(1) });
}

// ------------------------------------------------------------------ tray
function createTray() {
  const iconPath = path.join(__dirname, "..", "build", "tray.png");
  const img = fs.existsSync(iconPath) ? nativeImage.createFromPath(iconPath) : nativeImage.createEmpty();
  tray = new Tray(img.isEmpty() ? img : img.resize({ width: 16, height: 16 }));
  tray.setToolTip("Perfo Daily");
  createTrayMenu();
  tray.on("double-click", () => { win.show(); win.focus(); });
}

function createTrayMenu() {
  const updateItems = updateState.status === "downloaded"
    ? [{ label: `Zainstaluj aktualizację ${updateState.version}`, click: () => { quitting = true; autoUpdater.quitAndInstall(); } }]
    : updateState.status === "available" && process.platform !== "win32"
      ? [{ label: `Pobierz wersję ${updateState.version}…`, click: () => shell.openExternal(RELEASES_URL) }]
      : [];
  tray.setContextMenu(Menu.buildFromTemplate([
    ...updateItems,
    { label: "Pokaż Perfo Daily", click: () => { win.show(); win.focus(); } },
    { label: "Odśwież", click: () => win.webContents.reload() },
    { label: "Zmień serwer…", click: () => { win.show(); showConnect(); } },
    { label: "Resetuj hasło administratora…", click: resetAdmin },
    { type: "separator" },
    { label: `Wersja ${app.getVersion()} — sprawdź aktualizacje`, click: () => checkUpdates(true) },
    { type: "separator" },
    { label: "Uruchamiaj przy starcie systemu", type: "checkbox", checked: config.openAtLogin,
      click: (item) => { config.openAtLogin = item.checked; saveConfig(); app.setLoginItemSettings({ openAtLogin: item.checked }); } },
    { label: "Minimalizuj do zasobnika przy zamknięciu", type: "checkbox", checked: config.minimizeToTray,
      click: (item) => { config.minimizeToTray = item.checked; saveConfig(); } },
    { type: "separator" },
    { label: "Zakończ", click: () => { quitting = true; app.quit(); } },
  ]));
}

async function resetAdmin() {
  // działa tylko, gdy serwer jest na tym komputerze (endpoint przyjmuje wyłącznie 127.0.0.1)
  const origin = serverOrigin();
  if (!origin) { showConnect("Najpierw podaj adres serwera."); return; }
  try {
    const res = await session.defaultSession.fetch(origin + "/api/setup/reset-request", { method: "POST" });
    const data = await res.json();
    if (!res.ok || !data.reset_url) throw new Error(data.detail || "błąd");
    win.show(); win.loadURL(data.reset_url);
  } catch (e) {
    dialog.showMessageBox(win, { type: "info", message: "Reset hasła jest możliwy tylko z komputera, na którym działa serwer Perfo Daily.", detail: String(e && e.message ? e.message : e) });
  }
}

// ------------------------------------------------------------------ aktualizacje aplikacji
// Windows: electron-updater pobiera w tle i instaluje przy zamknięciu / z menu. macOS bez podpisu Apple
// nie może instalować aktualizacji automatycznie — pokazujemy powiadomienie z linkiem do pobrania.
function setupUpdates() {
  if (!app.isPackaged) return;
  autoUpdater.autoDownload = process.platform === "win32";
  autoUpdater.autoInstallOnAppQuit = true;
  autoUpdater.logger = null;
  autoUpdater.on("update-available", (info) => {
    updateState = { status: "available", version: info.version, url: RELEASES_URL };
    if (process.platform !== "win32") {
      notify("Nowa wersja Perfo Daily " + info.version, "Kliknij, aby pobrać ze strony wydań.", () => shell.openExternal(RELEASES_URL));
    }
    refreshTrayMenu();
  });
  autoUpdater.on("update-downloaded", (info) => {
    updateState = { status: "downloaded", version: info.version, url: RELEASES_URL };
    notify("Aktualizacja Perfo Daily " + info.version + " gotowa", "Zainstaluje się przy zamknięciu aplikacji. Kliknij, aby zainstalować teraz.", () => { quitting = true; autoUpdater.quitAndInstall(); });
    refreshTrayMenu();
  });
  autoUpdater.on("error", (err) => { updateState = { status: "error", version: null, url: RELEASES_URL }; console.error("updater:", err && err.message); });
  checkUpdates(false);
  setInterval(() => checkUpdates(false), 4 * 60 * 60 * 1000);
}
function checkUpdates(manual) {
  if (!app.isPackaged) { if (manual) dialog.showMessageBox({ message: "Sprawdzanie aktualizacji działa tylko w zainstalowanej wersji." }); return; }
  autoUpdater.checkForUpdates().then((r) => {
    if (manual && r && r.updateInfo && r.updateInfo.version === app.getVersion()) dialog.showMessageBox({ message: `Masz najnowszą wersję (${app.getVersion()}).` });
  }).catch((e) => { if (manual) dialog.showMessageBox({ type: "warning", message: "Nie udało się sprawdzić aktualizacji.", detail: String(e && e.message ? e.message : e) }); });
}
function notify(title, body, onClick) {
  if (!Notification.isSupported()) return;
  const n = new Notification({ title, body });
  if (onClick) n.on("click", onClick);
  n.show();
}
function refreshTrayMenu() { if (tray) createTrayMenu(); }

// ------------------------------------------------------------------ IPC (preload → main)
ipcMain.handle("perfo:get-config", () => ({ serverUrl: config.serverUrl, version: app.getVersion(), update: updateState }));
ipcMain.handle("perfo:set-server", async (_e, url) => {
  if (typeof url !== "string" || !isAllowedServer(url)) return { ok: false, error: "Dozwolone są adresy https:// lub http:// w sieci lokalnej / VPN." };
  const base = url.replace(/\/+$/, "");
  try {
    const res = await session.defaultSession.fetch(base + "/api/health", { method: "GET" });
    const data = await res.json();
    if (!res.ok || data.status !== "ok") return { ok: false, error: "Serwer odpowiedział, ale to nie jest Perfo Daily." };
  } catch (e) {
    return { ok: false, error: "Brak połączenia z serwerem: " + (e && e.message ? e.message : e) };
  }
  config.serverUrl = base;
  saveConfig();
  loadEntry();
  return { ok: true };
});
ipcMain.handle("perfo:change-server", () => { showConnect(); return true; });
ipcMain.handle("perfo:notify", (_e, title, body) => {
  if (Notification.isSupported()) {
    const n = new Notification({ title: String(title).slice(0, 100), body: String(body).slice(0, 400) });
    n.on("click", () => { win.show(); win.focus(); });
    n.show();
  }
  return true;
});
ipcMain.handle("perfo:set-badge", (_e, count) => {
  const n = Number(count) || 0;
  if (tray) tray.setToolTip(n > 0 ? `Perfo Daily — ${n} otwartych kart` : "Perfo Daily");
  if (process.platform === "win32" && win) {
    if (n > 0) {
      // nakładka z liczbą na ikonie w pasku zadań
      const size = 32, canvas = nativeImage.createEmpty();
      win.setOverlayIcon(badgeImage(n, size) || canvas, `${n} otwartych kart`);
    } else win.setOverlayIcon(null, "");
  } else if (app.setBadgeCount) app.setBadgeCount(n);
  return true;
});
ipcMain.handle("perfo:open-external", (_e, url) => {
  if (typeof url === "string" && /^https?:\/\//.test(url)) shell.openExternal(url);
  return true;
});

function badgeImage(n, size) {
  // prosty badge SVG → nativeImage
  const text = n > 99 ? "99+" : String(n);
  const svg = `<svg xmlns="http://www.w3.org/2000/svg" width="${size}" height="${size}"><circle cx="${size / 2}" cy="${size / 2}" r="${size / 2 - 1}" fill="#b91c1c"/><text x="50%" y="54%" dominant-baseline="middle" text-anchor="middle" font-family="Segoe UI, Arial" font-size="${text.length > 2 ? 13 : 17}" font-weight="700" fill="#fff">${text}</text></svg>`;
  try { return nativeImage.createFromDataURL("data:image/svg+xml;base64," + Buffer.from(svg).toString("base64")); } catch { return null; }
}

// ------------------------------------------------------------------ cykl życia
const gotLock = app.requestSingleInstanceLock({ version: app.getVersion() });
if (!gotLock) {
  app.quit();
} else {
  app.on("second-instance", (_e, _argv, _cwd, data) => {
    // po podmianie aplikacji w Applications stara wersja nadal działa w tle — ustąp miejsca nowej
    if (data && data.version && data.version !== app.getVersion()) { quitting = true; app.relaunch(); app.exit(0); return; }
    if (win) { win.show(); win.focus(); } });
  app.whenReady().then(() => {
    loadConfig();
    // uprawnienia stron: nic poza powiadomieniami
    session.defaultSession.setPermissionRequestHandler((_wc, permission, cb) => cb(permission === "notifications"));
    createWindow();
    createTray();
    app.setLoginItemSettings({ openAtLogin: !!config.openAtLogin });
    setupUpdates();
  });
  app.on("before-quit", () => { quitting = true; });
  app.on("window-all-closed", () => { if (process.platform !== "darwin") app.quit(); });
  app.on("activate", () => { if (win) win.show(); });
}
