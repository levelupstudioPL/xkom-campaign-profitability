// Most między stroną (z serwera) a Electronem — tylko wąski, jawny zestaw funkcji.
const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("perfoDesktop", {
  version: "0.4.10",
  getConfig: () => ipcRenderer.invoke("perfo:get-config"),
  setServer: (url) => ipcRenderer.invoke("perfo:set-server", url),
  changeServer: () => ipcRenderer.invoke("perfo:change-server"),
  notify: (title, body) => ipcRenderer.invoke("perfo:notify", title, body),
  setBadge: (count) => ipcRenderer.invoke("perfo:set-badge", count),
  openExternal: (url) => ipcRenderer.invoke("perfo:open-external", url),
});
