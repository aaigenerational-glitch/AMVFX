const { contextBridge, ipcRenderer } = require("electron");

contextBridge.exposeInMainWorld("amvfx", {
  api: (method, route, body) => ipcRenderer.invoke("api", method, route, body),
  apiPort: () => ipcRenderer.invoke("api-port"),
  pickFile: () => ipcRenderer.invoke("pick-file"),
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  openPath: (p) => ipcRenderer.invoke("open-path", p),
  openInstaller: () => ipcRenderer.invoke("open-installer"),
  userDataDir: () => ipcRenderer.invoke("user-data-dir"),
  relaunch: () => ipcRenderer.invoke("relaunch"),
  onUpdateCountdown: (fn) =>
    ipcRenderer.on("update-countdown", (_e, data) => fn(data)),
});
