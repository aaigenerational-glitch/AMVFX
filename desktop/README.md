# AMVFX Desktop

A real installed application (Electron), not a browser tab. The
Python engine runs as a local sidecar (`amvfx.desktop_api`, 127.0.0.1
only); the window is a navigation-pane app with sections: Home,
Generate Passes, Anime Relight, Presets, Extensions, Updates,
Customize (vertical pane or horizontal tabs, themes, accent colours,
density, animations, your own hero edit clip/GIF).

## Run from source

```bash
cd desktop
npm install
npm start            # the app
npm run installer    # the installer GUI
```

Or from the repo root: `python launch_amvfx.py` (uses Electron when
available, `--web` forces the browser UI, `--installer` opens the
installer GUI).

## Build installers

```bash
npm run dist:win     # NSIS installer
npm run dist:mac     # .dmg
npm run dist:linux   # AppImage
```

## Updates & your data

Auto-update checks run on a schedule (default daily) with a system
notification and a visible countdown you can cancel; manual check /
update lives in Updates, and the installer GUI does the same job with
progress + log. An update replaces only the app payload and host
extensions. Preserved forever: downloaded models, the venv, and
`~/.amvfx/` (settings, customization, custom presets, user
extensions). A model is removed only when a release's `models.json`
replaces or retires it, and the update screen / installer notifies
you first.

## Extensions

Built in: After Effects ScriptUI panel, After Effects CEP extension,
Blender add-on, DaVinci Resolve script, Fusion/Nuke EXR layout.
Add your own by dropping a manifest JSON into
`~/.amvfx/extensions/`:

```json
{"id": "my-tool", "name": "My Tool", "host": "Premiere Pro",
 "description": "...", "version": "1.0",
 "install_hint": "Copy ... to ..."}
```

It appears in the Extensions section with an enable/disable toggle.
