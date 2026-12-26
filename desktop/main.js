// AMVFX desktop shell (Electron).
// A real installed application window - not a browser tab. Spawns the
// Python sidecar (amvfx.desktop_api) on 127.0.0.1, loads the renderer,
// schedules auto-update checks, and can open as the installer GUI
// (`AMVFX --installer`, also from Updates > Open installer).
const { app, BrowserWindow, ipcMain, dialog, Notification, shell,
        screen, session } =
  require("electron");
const { spawn } = require("child_process");
const crypto = require("crypto");
const fs = require("fs");
const http = require("http");
const os = require("os");
const path = require("path");
const { fileURLToPath } = require("url");

const INSTALLER_MODE = process.argv.includes("--installer");
// Window background before first paint, per saved theme (mirrors
// renderer styles.css --bg; a test pins them equal). It was
// hardcoded midnight, so sakura/neon/forest users got a midnight
// flash on every launch and around every resize repaint.
const THEME_BG = {
  midnight: "#0b0b14", sakura: "#1d0f1e", neon: "#050a18",
  mono: "#101010", sunset: "#1c0f14", forest: "#0a1712",
};
function themeBgColor(theme) {
  return THEME_BG[theme] || THEME_BG.midnight;
}
function savedThemeBg() {
  // Settings live in ~/.amvfx/settings.json (amvfx/settings.py);
  // read-only here, any failure falls back to midnight.
  try {
    const saved = JSON.parse(fs.readFileSync(
      path.join(os.homedir(), ".amvfx", "settings.json"), "utf8"));
    return themeBgColor(saved && saved.theme);
  } catch (e) { return THEME_BG.midnight; }
}
const APP_DIR = app.isPackaged
  ? process.resourcesPath
  : path.join(__dirname, "..");
let apiPort = null;
// Per-launch session token for the Python sidecar: binding 127.0.0.1
// alone lets any local process / website that finds the port drive
// generate, update-apply and /file. The token never leaves this
// process + the trusted local renderer (for /file media URLs).
const apiToken = crypto.randomBytes(32).toString("hex");
let apiProc = null;
let apiStarting = null;
let mainWindow = null;
let installerWindow = null;
let updateTimer = null;
let updateScheduleSeq = 0;
let cudaInstallProc = null;
let cudaInstallCancelled = false;

function pythonCmd() {
  const venvPy = process.platform === "win32"
    ? path.join(APP_DIR, ".venv", "Scripts", "python.exe")
    : path.join(APP_DIR, ".venv", "bin", "python");
  if (fs.existsSync(venvPy)) return venvPy;
  return process.platform === "win32" ? "python" : "python3";
}

function startApi() {
  if (apiPort) return Promise.resolve(apiPort);
  // Single-flight: boot() on app-ready and again on macOS
  // "activate" (or a second boot while the first engine was still
  // starting) each spawned an engine; the loser's process leaked
  // and apiPort pointed at whichever announced last.
  if (apiStarting) return apiStarting;
  apiStarting = startApiOnce().finally(() => { apiStarting = null; });
  return apiStarting;
}

function startApiOnce() {
  return new Promise((resolve, reject) => {
    let settled = false;
    const settle = (fn, v) => { if (!settled) { settled = true;
      clearTimeout(timer); fn(v); } };
    apiProc = spawn(pythonCmd(),
      ["-m", "amvfx.desktop_api", "--port", "0"],
      { cwd: APP_DIR,
        // AMVFX_PACKAGED: the engine must refuse in-app payload
        // updates in a packaged build (shell/renderer load from
        // the asar; the updater would swap the resources copy
        // nothing loads). See amvfx/updater.py PACKAGED_NOTE.
        env: { ...Object.fromEntries(Object.entries(process.env).filter(([k]) => !["PYTHONPATH","PYTHONHOME"].includes(k))), AMVFX_API_TOKEN: apiToken,
               AMVFX_PACKAGED: app.isPackaged ? "1" : "0" } });
    let buf = "", errTail = "";
    apiProc.stdout.on("data", (chunk) => {
      buf += chunk.toString();
      if (buf.length > 65536) buf = buf.slice(-4096);
      const m = buf.match(/AMVFX_API_PORT=(\d+)/);
      if (m) { apiPort = Number(m[1]); settle(resolve, apiPort); }
    });
    apiProc.stderr.on("data", (c) => {
      console.error("[amvfx-api]", c.toString());
      // Keep the last lines: if the engine dies before announcing
      // its port, they are the only clue the error dialog can show.
      errTail = (errTail + c.toString()).slice(-2000);
    });
    // A missing/unrunnable Python emits 'error', not 'exit': with no
    // handler that was an uncaught main-process exception and the
    // start promise only settled on the 30s timeout.
    const proc = apiProc;
    proc.on("error", (e) => {
      if (apiProc === proc) { apiPort = null; apiProc = null; }
      settle(reject, new Error("could not launch the AMVFX engine (" +
        pythonCmd() + "): " + e.message));
    });
    proc.on("exit", (code) => {
      const wasUp = !!apiPort && apiProc === proc;
      if (apiProc === proc) { apiPort = null; apiProc = null; }
      if (!wasUp) settle(reject, new Error(
        "AMVFX engine exited (code " + code + ")" +
        (errTail.trim() ? ":\n" + errTail.trim() : "")));
    });
    const timer = setTimeout(() => {
      if (apiProc) apiProc.kill();  // never leave a hung engine behind
      settle(reject, new Error("AMVFX engine did not start within " +
        "30 seconds" + (errTail.trim() ? ":\n" + errTail.trim() : "")));
    }, 30000);
  });
}

// Node's request.setTimeout is SOCKET INACTIVITY, and the engine
// sends nothing until a synchronous route finishes -- so one flat
// 120s cap killed slow-but-healthy work and reported "engine timed
// out" while it kept running (the installer update and the FFmpeg
// pip install, both now polled jobs, were the worst cases). The
// remaining synchronous routes that can legitimately run long get
// a budget that matches the work; everything else keeps 120s so a
// genuinely hung engine still surfaces. Pure helper for tests.
function apiTimeoutMs(route) {
  const pathOnly = String(route || "").split("?")[0];
  if (pathOnly === "/api/update/apply" ||
      pathOnly === "/api/ffmpeg/install") return 900000;
  if (pathOnly === "/api/extensions/sync" ||
      pathOnly === "/api/stage" ||
      pathOnly === "/api/looks/apply" ||
      pathOnly === "/api/looks/previews" ||
      pathOnly === "/api/relight-frame" ||
      pathOnly === "/api/system-check" ||
      pathOnly === "/api/benchmark") return 300000;
  return 120000;
}

function api(method, route, body) {
  if (!apiPort) return Promise.reject(new Error(
    "AMVFX engine is not running — restart AMVFX; if it keeps " +
    "happening, run the installer (Install / Update) to repair it"));
  return new Promise((resolve, reject) => {
    const data = body ? JSON.stringify(body) : null;
    const req = http.request(
      { host: "127.0.0.1", port: apiPort, path: route, method,
        headers: { "X-AMVFX-Token": apiToken,
                   ...(data ? { "Content-Type": "application/json",
                                "Content-Length":
                                  Buffer.byteLength(data) } : {}) } },
      (res) => {
        let buf = "";
        // Settle exactly once, on EVERY terminal path: a socket
        // failure after headers arrive (engine OOM-killed mid-
        // body) is delivered to the response stream, not the
        // request, and the inactivity timeout does not fire on
        // a destroyed socket -- without res error/aborted
        // handlers the promise never settled, job polling hung
        // forever and one hung settings save poisoned the save
        // chain for every later save.
        let settled = false;
        const done = (fn, value) => {
          if (!settled) { settled = true; fn(value); }
        };
        res.on("data", (c) => (buf += c));
        res.on("end", () => {
          try { done(resolve, JSON.parse(buf || "{}")); }
          catch (e) { done(reject, e); }
        });
        res.on("error", (e) => done(reject, e));
        res.on("aborted", () => done(reject, new Error(
          "AMVFX engine connection aborted mid-response — " +
          "restart AMVFX; if it keeps happening, run the " +
          "installer (Install / Update) to repair it")));
      });
    req.setTimeout(apiTimeoutMs(route), () => req.destroy(
      new Error("AMVFX engine timed out")));
    req.on("error", reject);
    if (data) req.write(data);
    req.end();
  });
}

// ---- auto-update: scheduled checks, notify, countdown, then apply ----
async function scheduleAutoUpdate() {
  clearTimeout(updateTimer);
  const seq = ++updateScheduleSeq;
  let settings;
  try { settings = (await api("GET", "/api/status")).settings; }
  catch (e) { return; }
  if (seq !== updateScheduleSeq) return; // a newer schedule owns it
  if (!settings || !settings.auto_update) return;
  const intervalMs = Math.max(1, settings.update_interval_hours) * 3600e3;
  const last = (settings.last_update_check || 0) * 1000;
  const wait = Math.max(60e3, last + intervalMs - Date.now());
  updateTimer = setTimeout(async () => {
    if (seq !== updateScheduleSeq) return;
    const info = await api("GET", "/api/update/check").catch(() => null);
    // Patch only the timestamp: posting the whole settings object
    // read before the (slow) check would revert any preference
    // the user changed while the check was in flight.
    await api("POST", "/api/settings",
      { last_update_check: Math.floor(Date.now() / 1000) })
      .catch(() => {});
    if (info && info.update_available) {
      // Re-read settings: the copy captured when the timer was
      // armed can be hours old. Turning auto-update OFF (or
      // changing the countdown) in the meantime must be honoured,
      // not overridden by the stale snapshot.
      let fresh = null;
      try { fresh = (await api("GET", "/api/status")).settings; }
      catch (e) { /* fall back to the armed snapshot below */ }
      if (fresh && !fresh.auto_update) {
        scheduleAutoUpdate();
        return;
      }
      const effective = fresh || settings;
      // 0 is a real setting ("update immediately", range 0-3600);
      // `|| 60` silently turned it back into a 60s countdown.
      const countdown = Number.isFinite(
        effective.update_countdown_seconds)
        ? effective.update_countdown_seconds : 60;
      const modelNote = (info.model_changes || [])
        .map((c) => `Model ${c.change}: ${c.model}`).join("\n");
      // The countdown lives in the main renderer: in installer
      // mode (or with the main window closed on macOS) nobody
      // receives it, so "Auto-updating in Xs" was a false promise
      // and the update silently never applied.
      // Packaged build: in-app apply cannot replace the asar
      // shell/renderer (info.apply_blocked), so a countdown
      // promising "Auto-updating in Xs" would fire, sync only
      // host extensions, and report up-to-date. Notify with
      // the real route instead; no countdown is armed.
      const canCountdown = !!mainWindow && !INSTALLER_MODE &&
        !info.apply_blocked;
      if (Notification.isSupported()) {
        const note = new Notification({
          title: `AMVFX ${info.latest} available`,
          body: (info.apply_blocked
            ? `Download and install the new packaged release ` +
              `to update. `
            : canCountdown
            ? `Auto-updating in ${countdown}s. `
            : "Open AMVFX (Updates tab) to install it. ") +
            `Settings, custom presets, models and venv are ` +
            `preserved.` + (modelNote ? "\n" + modelNote : ""),
        });
        // Clicking the notification used to do nothing at all:
        // Electron emits 'click' on the Notification object, but
        // nobody listened, so the one obvious way to reach the
        // update (or cancel the countdown) was a dead end. Bring
        // the window forward and land on Updates; in installer
        // mode the window already is the installer.
        note.on("click", () => {
          if (mainWindow && !mainWindow.isDestroyed()) {
            focusWindow(mainWindow);
            if (!INSTALLER_MODE)
              mainWindow.webContents.send("show-section", "updates");
          } else if (!INSTALLER_MODE) {
            openInstallerWindow();
          }
        });
        note.show();
      }
      if (canCountdown) {
        mainWindow.webContents.send("update-countdown",
          { seconds: countdown, latest: info.latest,
            model_changes: info.model_changes || [] });
      }
      // The renderer owns the visible countdown + cancel button; it
      // calls update:apply when the timer reaches zero.
    }
    scheduleAutoUpdate();
  }, Math.min(wait, 2147483647));
}

// The preload bridge (engine API + session token, pickers,
// relaunch) is injected on EVERY navigation, and nothing stopped
// one: dropping a clip anywhere except the Generate player stage
// navigated the window to that file (app gone, bridge live on the
// dropped page), and any future external link would hand the
// bridge to a website. Per Electron's security guidance, limit
// navigation to the app's own renderer pages and deny renderer-
// created windows, sending http(s) to the system browser instead.
const RENDERER_DIR = path.join(__dirname, "renderer");
function isRendererPage(url) {
  try {
    const p = fileURLToPath(url);
    return path.dirname(p) === RENDERER_DIR &&
      ["index.html", "installer.html"].includes(path.basename(p));
  } catch (e) { return false; }
}
function guardWindow(win) {
  win.webContents.on("will-navigate", (e, url) => {
    if (!isRendererPage(url)) e.preventDefault();
  });
  win.webContents.setWindowOpenHandler(({ url }) => {
    if (/^https?:\/\//i.test(url))
      shell.openExternal(url).catch(() => {});
    return { action: "deny" };
  });
  win.webContents.on("will-attach-webview", (e) => e.preventDefault());
}

// Renderer permissions (Electron security checklist item 5):
// with no handler, Chromium permission requests from the renderer
// are granted by default. AMVFX needs exactly one capability —
// clipboard read/write for copy/paste of payloads and paths —
// and never camera, microphone, geolocation or notifications
// (update notifications are main-process). Allow only clipboard;
// deny everything else, including for any page that somehow
// loads in this session. Pure helper so tests can run it.
function rendererPermissionAllowed(permission) {
  return permission === "clipboard-read" ||
         permission === "clipboard-sanitized-write";
}
function installPermissionHandler() {
  session.defaultSession.setPermissionRequestHandler(
    (_wc, permission, callback) =>
      callback(rendererPermissionAllowed(permission)));
  if (session.defaultSession.setPermissionCheckHandler)
    session.defaultSession.setPermissionCheckHandler(
      (_wc, permission) => rendererPermissionAllowed(permission));
}

// ---- window state: remember size/position/maximized per window ----
// Every launch reopened at 1280x820 wherever the OS put it, losing
// the user's monitor/layout. Electron 33 has no built-in window
// state persistence, so save getNormalBounds()+isMaximized() to
// ~/.amvfx (preserved across updates) and restore it — but only
// when the saved rectangle still overlaps a connected display
// enough to grab: unplugging a monitor must not strand the window
// off-screen. Pure helper so tests can run it under node.
function sanitizeWindowState(state, workAreas, defaults) {
  const d = defaults || {};
  const fallback = { width: d.width || 1280, height: d.height || 820,
                     maximized: false };
  const areas = (workAreas || []).filter((a) => a &&
    [a.x, a.y, a.width, a.height].every(Number.isFinite) &&
    a.width > 0 && a.height > 0);
  if (!state || typeof state !== "object" || !areas.length)
    return fallback;
  const num = (v) => (Number.isFinite(Number(v)) ? Math.round(Number(v))
                                                  : null);
  const x = num(state.x), y = num(state.y);
  let width = num(state.width), height = num(state.height);
  if (x === null || y === null || !width || !height) return fallback;
  width = Math.max(d.minWidth || 320, width);
  height = Math.max(d.minHeight || 240, height);
  // A saved size larger than every display combined (monitor
  // removed, corrupt state) can never be fully seen and its
  // resize edges sit off-screen. Clamp to the union bounding box
  // of the work areas — spanning two monitors stays allowed.
  const unionW = Math.max(...areas.map((a) => a.x + a.width)) -
                 Math.min(...areas.map((a) => a.x));
  const unionH = Math.max(...areas.map((a) => a.y + a.height)) -
                 Math.min(...areas.map((a) => a.y));
  width = Math.min(width, unionW);
  height = Math.min(height, unionH);
  let best = null, bestOverlap = 0;
  for (const a of areas) {
    const ow = Math.min(x + width, a.x + a.width) - Math.max(x, a.x);
    const oh = Math.min(y + height, a.y + a.height) - Math.max(y, a.y);
    if (ow > 0 && oh > 0 && ow * oh > bestOverlap) {
      bestOverlap = ow * oh; best = { area: a, ow, oh };
    }
  }
  if (!best || best.ow < 120 || best.oh < 40) {
    // Stranded (monitor gone / corrupt): centre the saved size,
    // clamped to the primary work area, instead of losing it.
    const a = areas[0];
    width = Math.min(width, a.width); height = Math.min(height, a.height);
    return { x: a.x + Math.round((a.width - width) / 2),
             y: a.y + Math.round((a.height - height) / 2),
             width, height, maximized: !!state.maximized };
  }
  return { x, y, width, height, maximized: !!state.maximized };
}
const WINDOW_STATE_FILE = path.join(os.homedir(), ".amvfx",
                                    "window-state.json");
function loadWindowState(key, defaults) {
  let saved = null;
  try {
    saved = JSON.parse(fs.readFileSync(WINDOW_STATE_FILE, "utf8"))[key];
  } catch (e) { /* first run / corrupt: defaults below */ }
  let areas = [];
  try { areas = screen.getAllDisplays().map((dsp) => dsp.workArea); }
  catch (e) { /* screen unavailable: defaults */ }
  return sanitizeWindowState(saved, areas, defaults);
}
function trackWindowState(win, key) {
  let timer = null;
  const save = () => {
    try {
      if (win.isDestroyed()) return;
      let all = {};
      try { all = JSON.parse(fs.readFileSync(WINDOW_STATE_FILE, "utf8")); }
      catch (e) { /* start fresh */ }
      if (!all || typeof all !== "object") all = {};
      // Normal bounds, not getBounds(): maximized bounds saved as
      // the restore size would un-maximize to a full-screen window.
      all[key] = { ...win.getNormalBounds(),
                   maximized: win.isMaximized() };
      fs.mkdirSync(path.dirname(WINDOW_STATE_FILE), { recursive: true });
      const tmp = WINDOW_STATE_FILE + ".tmp";
      fs.writeFileSync(tmp, JSON.stringify(all));
      fs.renameSync(tmp, WINDOW_STATE_FILE);
    } catch (e) { /* never block closing on a state write */ }
  };
  const queue = () => { clearTimeout(timer);
                        timer = setTimeout(save, 500); };
  win.on("resize", queue);
  win.on("move", queue);
  win.on("close", save);
}

function createWindow() {
  const key = INSTALLER_MODE ? "installer" : "main";
  const state = loadWindowState(key,
    { width: 1280, height: 820, minWidth: 900, minHeight: 600 });
  mainWindow = new BrowserWindow({
    x: state.x, y: state.y, width: state.width,
    height: state.height, minWidth: 900, minHeight: 600,
    backgroundColor: savedThemeBg(),
    title: INSTALLER_MODE ? "AMVFX Installer" : "AMVFX",
    icon: path.join(__dirname, "assets",
      process.platform === "win32" ? "icon.ico" : "icon.png"),
    autoHideMenuBar: true,
    webPreferences: {
      preload: path.join(__dirname, "preload.js"),
      contextIsolation: true, nodeIntegration: false,
      // Explicit, not default-reliant (Electron security checklist
      // items 3/4/7): sandbox has defaulted on since Electron 20
      // and the preload only uses sandboxed-safe modules
      // (contextBridge/ipcRenderer/webUtils), so pin it — a future
      // edit must not silently drop the OS-level renderer sandbox.
      sandbox: true,
      // The renderer owns the auto-update countdown tick, job
      // polling and player transport timers; Chromium throttles
      // timers in background/minimized windows by default, so a
      // minimized AMVFX showed a stale countdown and applied the
      // update late. Keep its timers honest while minimized.
      backgroundThrottling: false,
    },
  });
  if (state.maximized) mainWindow.maximize();
  trackWindowState(mainWindow, key);
  mainWindow.on("closed", () => { mainWindow = null; });
  guardWindow(mainWindow);
  mainWindow.loadFile(path.join(__dirname, "renderer",
    INSTALLER_MODE ? "installer.html" : "index.html"));
}

ipcMain.handle("api", (_e, method, route, body) => api(method, route, body));

// Isolated CUDA runtime install (v0.321.0): the engine imports
// torch/onnxruntime, and Windows locks loaded DLLs against pip
// replacement (John: onnxruntime-directml pip exit 1 after torch
// succeeded). Stop the engine, run the helper (which never
// imports torch/ORT itself), forward JSON-line progress, then
// restart the engine whatever happened.
async function stopEngine() {
  const old = apiProc; apiPort = null;
  if (old) {
    await new Promise((res) => {
      old.once("exit", res); old.kill(); setTimeout(res, 5000);
    });
    if (apiProc === old) apiProc = null;
  }
}
ipcMain.handle("cancel-cuda-install", () => {
  if (!cudaInstallProc) return { cancelling: false };
  cudaInstallCancelled = true;
  const proc = cudaInstallProc;
  if (process.platform === "win32") {
    try {
      require("child_process").execFileSync(
        "taskkill", ["/PID", String(proc.pid), "/T", "/F"],
        { timeout: 10000 });
    } catch (e) { try { proc.kill(); } catch (e2) {} }
  } else {
    try { proc.kill(); } catch (e) {}
  }
  return { cancelling: true };
});
ipcMain.handle("install-cuda-runtime", async (e, force) => {
  if (cudaInstallProc) return { ok: false,
    error: "CUDA runtime install already running" };
  cudaInstallCancelled = false;
  await stopEngine();
  let result = null, error = "", detail = {}, logTail = [];
  let stderrTail = "";
  try {
    await new Promise((resolve) => {
      const env = { ...Object.fromEntries(Object.entries(process.env)
        .filter(([k]) => !["PYTHONPATH", "PYTHONHOME"].includes(k))),
        AMVFX_CUDA_INSTALL_ISOLATED: "1" };
      const proc = spawn(pythonCmd(),
        ["-u", "-m", "amvfx.cuda_install_helper",
         ...(force ? ["--force"] : [])],
        { cwd: APP_DIR, env });
      cudaInstallProc = proc;
      let buf = "";
      proc.stdout.on("data", (chunk) => {
        buf += chunk.toString();
        const lines = buf.split(/\r?\n/);
        buf = lines.pop() || "";
        for (const line of lines) {
          if (!line.trim()) continue;
          let payload = null;
          try { payload = JSON.parse(line); } catch (err) {}
          if (!payload) continue;
          if (payload.type === "progress") {
            if (payload.detail && Array.isArray(
                payload.detail.log_tail))
              logTail = payload.detail.log_tail;
            if (!e.sender.isDestroyed())
              e.sender.send("cuda-install-progress", payload);
          } else if (payload.type === "result") {
            result = payload.result;
          } else if (payload.type === "error") {
            error = payload.error || "CUDA install failed";
            detail = payload.detail || {};
            if (Array.isArray(payload.log_tail) &&
                payload.log_tail.length)
              logTail = payload.log_tail;
          }
        }
      });
      proc.stderr.on("data", (c) => {
        stderrTail = (stderrTail + c.toString()).slice(-4000);
      });
      proc.on("error", (err) => {
        error = "could not launch CUDA install helper (" +
          pythonCmd() + "): " + err.message;
        resolve();
      });
      proc.on("exit", (code) => {
        if (!result && !error) {
          error = cudaInstallCancelled
            ? "CUDA runtime install cancelled — Retry resumes " +
              "from the pip cache; verified pieces are skipped"
            : "CUDA install helper exited (code " + code + ")" +
              (stderrTail.trim() ? ": " + stderrTail.trim() : "");
        }
        resolve();
      });
    });
  } finally {
    cudaInstallProc = null;
    try { await startApi(); }
    catch (err) {
      error = (error ? error + " " : "") +
        "Engine restart after install failed: " + err.message;
    }
  }
  return { ok: !!result && !error, result, error, detail,
           log_tail: logTail, cancelled: cudaInstallCancelled };
});
ipcMain.handle("api-port", () => apiPort);
ipcMain.handle("restart-engine", async () => {
  await stopEngine();
  return startApi();
});
ipcMain.handle("api-token", () => apiToken);
// Dialogs parent to the window that asked: hardcoding mainWindow
// made installer-window dialogs modal to the main window (or
// parentless once it closed on macOS, where Electron wants the
// argument omitted, not null).
function senderWindow(e) {
  return BrowserWindow.fromWebContents(e.sender) || mainWindow;
}
async function showOpen(e, options) {
  const win = senderWindow(e);
  return win ? dialog.showOpenDialog(win, options)
             : dialog.showOpenDialog(options);
}

ipcMain.handle("pick-file", async (e, kind) => {
  // Two accepted-type sets share this dialog and they differ:
  // Generate/preview take avi/tif but not avif; the hero takes
  // avif but cannot display avi/tif. One shared filter hid avif
  // from the hero Browse… (the hero note even tells users to use
  // avif) while offering it avi/tif files it then rejects.
  // Electron filter extensions are bare names, no dots/wildcards.
  const filters = kind === "lut"
    ? [{ name: "3D LUT (.cube)", extensions: ["cube"] }]
    : kind === "hero"
    ? [{ name: "Hero clips & images",
         extensions: ["mp4", "webm", "mov", "m4v", "mkv",
                      "png", "jpg", "jpeg", "gif", "webp", "bmp",
                      "avif"] }]
    : [{ name: "Clips & images",
         extensions: ["mp4", "mov", "mkv", "webm", "m4v", "avi",
                      "png", "jpg", "jpeg", "gif", "webp", "bmp",
                      "tif", "tiff"] }];
  const r = await showOpen(e, {
    properties: ["openFile"],
    filters,
  });
  return r.canceled ? "" : r.filePaths[0];
});
ipcMain.handle("pick-files", async (e) => {
  // Media bin import: many files at once, audio included.
  const r = await showOpen(e, {
    properties: ["openFile", "multiSelections"],
    filters: [{ name: "Media (video, image, audio)",
      extensions: ["mp4", "mov", "mkv", "webm", "m4v", "avi",
                   "png", "jpg", "jpeg", "gif", "webp", "bmp",
                   "tif", "tiff", "avif", "mp3", "wav", "m4a",
                   "aac", "ogg", "flac", "opus"] }],
  });
  return r.canceled ? [] : r.filePaths;
});
ipcMain.handle("pick-folder", async (e) => {
  const r = await showOpen(e, { properties: ["openDirectory"] });
  return r.canceled ? "" : r.filePaths[0];
});
// Format-aware save dialog (G5, UI redo): saveFile(name) keeps
// the old PNG-only behaviour; saveFile(name, filters) takes
// Electron filter objects ({name, extensions:[bare exts]}) so
// Export/Stage can offer video/sequence names. Filters are
// sanitised here -- the renderer cannot inject dialog options.
function cleanSaveFilters(filters) {
  if (!Array.isArray(filters)) return null;
  const clean = [];
  for (const f of filters.slice(0, 8)) {
    if (!f || typeof f !== "object") continue;
    const extensions = (Array.isArray(f.extensions)
      ? f.extensions : [])
      .map((x) => String(x).replace(/^\./, "").toLowerCase())
      .filter((x) => /^[a-z0-9]{1,10}$/.test(x))
      .slice(0, 12);
    if (!extensions.length) continue;
    clean.push({
      name: typeof f.name === "string" && f.name.trim()
        ? f.name.trim().slice(0, 60) : extensions.join(", "),
      extensions,
    });
  }
  return clean.length ? clean : null;
}
ipcMain.handle("save-file", async (e, defaultName, filters) => {
  const win = senderWindow(e);
  const options = {
    defaultPath: defaultName || "amvfx-stage.png",
    filters: cleanSaveFilters(filters) ||
      [{ name: "PNG image", extensions: ["png"] }],
  };
  const r = win ? await dialog.showSaveDialog(win, options)
                : await dialog.showSaveDialog(options);
  return r.canceled ? "" : r.filePath;
});
// shell.openPath resolves to an error string ("" = opened); a
// non-string/empty path from the renderer must say so, not throw
// in the main process or silently open nothing.
ipcMain.handle("open-path", (_e, p) =>
  typeof p === "string" && p.trim()
    ? shell.openPath(p)
    : "no path to open");
function focusWindow(win) {
  if (!win || win.isDestroyed()) return false;
  if (win.isMinimized()) win.restore();
  win.focus();
  return true;
}
// The second instance's argv carries its intent: launching the
// installer shortcut while AMVFX was already running used to
// just focus the main window and silently drop --installer, so
// the installer never opened. Pure helper so tests can run it
// under node. (Electron may append its own switches; only an
// exact --installer token counts.)
function secondInstanceWantsInstaller(argv) {
  return Array.isArray(argv) && argv.includes("--installer");
}
function openInstallerWindow() {
  // One installer window: every click used to open another, and
  // two installer windows could run update-apply over the same
  // install folder at once (each with its own busy flag).
  if (installerWindow) {
    focusWindow(installerWindow);
    return true;
  }
  const state = loadWindowState("installer",
    { width: 880, height: 640, minWidth: 640, minHeight: 480 });
  const win = new BrowserWindow({
    x: state.x, y: state.y, width: state.width, height: state.height,
    minWidth: 640, minHeight: 480, backgroundColor: savedThemeBg(),
    title: "AMVFX Installer", autoHideMenuBar: true,
    icon: path.join(__dirname, "assets",
      process.platform === "win32" ? "icon.ico" : "icon.png"),
    webPreferences: { preload: path.join(__dirname, "preload.js"),
      contextIsolation: true, nodeIntegration: false,
      sandbox: true, backgroundThrottling: false },
  });
  installerWindow = win;
  if (state.maximized) win.maximize();
  trackWindowState(win, "installer");
  win.on("closed", () => { installerWindow = null; });
  guardWindow(win);
  win.loadFile(path.join(__dirname, "renderer", "installer.html"));
  return true;
}
ipcMain.handle("open-installer", () => openInstallerWindow());
// The Updates-tab toggle only saved settings: turning auto-update
// ON after booting with it off scheduled nothing until relaunch,
// and turning it off left the armed timer to fire (its handler
// re-reads settings, so it would not apply -- but the next check
// was still scheduled against the user's new choice). Re-arm
// from the saved settings on every change.
ipcMain.handle("reschedule-auto-update", () => {
  scheduleAutoUpdate();
  return true;
});
ipcMain.handle("relaunch", () => {
  // Auto restart + reopen after updating: relaunch the app (new
  // payload) and quit this instance; user data is untouched.
  if (apiProc) apiProc.kill();
  app.relaunch();
  app.exit(0);
  return true;
});
ipcMain.handle("user-data-dir", () =>
  path.join(os.homedir(), ".amvfx"));

if (!app.requestSingleInstanceLock()) {
  app.quit();
} else {
  app.on("second-instance", (_e, argv) => {
    if (secondInstanceWantsInstaller(argv) && !INSTALLER_MODE) {
      openInstallerWindow();
    } else if (mainWindow) {
      focusWindow(mainWindow);
    } else {
      // macOS: all windows closed kills the engine but keeps the
      // app (and the single-instance lock) alive; a relaunch then
      // landed here with no window to focus and did nothing.
      boot();
    }
  });
  // Engine-start failure must be visible with the fix: an unhandled
  // rejection here opened no window at all, so a broken venv/Python
  // looked like AMVFX simply not launching.
  let booting = false;
  async function boot() {
    // activate + second-instance can both fire while the engine
    // is still starting; without this each opened its own window.
    if (booting) return;
    booting = true;
    try {
      await startApi();
    } catch (e) {
      dialog.showErrorBox("AMVFX engine could not start",
        e.message + "\n\nFix: run the AMVFX installer again " +
        "(Install / Update) to repair the app and its Python " +
        "environment — your models, settings and custom presets " +
        "are preserved. If it still fails, the message above is " +
        "the engine's own error.");
      booting = false;
      app.quit();
      return;
    }
    createWindow();
    scheduleAutoUpdate();
    booting = false;
  }
  app.whenReady().then(() => {
    installPermissionHandler();
    boot();
    app.on("activate", () => {
      // window-all-closed killed the engine (macOS): boot restarts it
      if (BrowserWindow.getAllWindows().length === 0) boot();
    });
  });
}
app.on("window-all-closed", () => {
  clearTimeout(updateTimer);
  updateScheduleSeq++; // an armed check must not fire into a dead engine
  if (apiProc) apiProc.kill();
  if (process.platform !== "darwin") app.quit();
});
