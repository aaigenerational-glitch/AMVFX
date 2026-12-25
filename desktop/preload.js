const { contextBridge, ipcRenderer, webUtils } = require("electron");

contextBridge.exposeInMainWorld("amvfx", {
  api: (method, route, body) => ipcRenderer.invoke("api", method, route, body),
  apiPort: () => ipcRenderer.invoke("api-port"),
  apiToken: () => ipcRenderer.invoke("api-token"),
  pickFile: (kind) => ipcRenderer.invoke("pick-file", kind),
  pickFiles: () => ipcRenderer.invoke("pick-files"),
  pickFolder: () => ipcRenderer.invoke("pick-folder"),
  // saveFile(name) = PNG dialog (old call); saveFile(name, filters)
  // = format-aware dialog, filters = [{name, extensions:[...]}].
  saveFile: (defaultName, filters) =>
    ipcRenderer.invoke("save-file", defaultName, filters),
  openPath: (p) => ipcRenderer.invoke("open-path", p),
  openInstaller: () => ipcRenderer.invoke("open-installer"),
  rescheduleAutoUpdate: () =>
    ipcRenderer.invoke("reschedule-auto-update"),
  userDataDir: () => ipcRenderer.invoke("user-data-dir"),
  relaunch: () => ipcRenderer.invoke("relaunch"),
  restartEngine: () => ipcRenderer.invoke("restart-engine"),
  // Electron >=32 removed File.path; dropped-file paths come from here.
  pathForFile: (file) => {
    try { return webUtils.getPathForFile(file); } catch (e) { return ""; }
  },
  onUpdateCountdown: (fn) =>
    ipcRenderer.on("update-countdown", (_e, data) => fn(data)),
  onShowSection: (fn) =>
    ipcRenderer.on("show-section", (_e, section) => fn(section)),
});
