"""Desktop app core: settings, custom presets, extensions, updater
preservation, model-change notices, API handler, DaVinci script."""
import json
import os
import zipfile

import pytest

from amvfx import desktop_api, settings as user_settings, updater


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    monkeypatch.setenv("AMVFX_USER_DIR", str(tmp_path / "user"))
    return tmp_path / "user"


def test_settings_roundtrip_and_custom_presets(user_dir):
    saved = user_settings.save_settings(
        {"theme": "sakura", "nav_layout": "horizontal",
         "accent": "#123456", "bogus": 1})
    assert saved["theme"] == "sakura" and "bogus" not in saved
    assert user_settings.load_settings()["nav_layout"] == "horizontal"
    user_settings.save_custom_preset("My Look", {"cel_steps": 4})
    assert list(user_settings.load_custom_presets()) == ["My Look"]
    user_settings.delete_custom_preset("My Look")
    assert user_settings.load_custom_presets() == {}


def test_extensions_builtin_and_user_manifest(user_dir):
    exts = user_settings.list_extensions(
        os.path.dirname(os.path.dirname(os.path.abspath(__file__))))
    ids = {e["id"] for e in exts}
    assert {"ae-scriptui", "ae-cep", "blender", "davinci"} <= ids
    assert all(e["present"] for e in exts if e["builtin"])
    ext_dir = user_dir / "extensions"
    ext_dir.mkdir(parents=True)
    (ext_dir / "mine.json").write_text(json.dumps(
        {"id": "mine", "name": "My Tool", "host": "Premiere"}))
    user_settings.set_extension_enabled("blender", False)
    exts = {e["id"]: e for e in user_settings.list_extensions()}
    assert exts["mine"]["builtin"] is False
    assert exts["blender"]["enabled"] is False


def test_model_changes_and_schedule():
    notices = updater.model_changes(
        {"models": {"a": {"repo": "x/1"}, "b": {"repo": "y"}}},
        {"models": {"a": {"repo": "x/2"}, "c": {"repo": "z"}}})
    kinds = {(n["model"], n["change"]) for n in notices}
    assert kinds == {("a", "replaced"), ("b", "removed"), ("c", "added")}
    assert updater.next_check_due(
        {"auto_update": False}, 10 ** 10) == (False, None)
    due, wait = updater.next_check_due(
        {"auto_update": True, "update_interval_hours": 24,
         "last_update_check": 0}, 90000)
    assert due and wait == 0


def test_update_preserves_user_data_and_removes_stale(tmp_path):
    app = tmp_path / "AMVFX"
    (app / ".venv").mkdir(parents=True)
    (app / ".venv" / "keep.txt").write_text("venv")
    (app / "models").mkdir()
    (app / "models" / "keep.bin").write_text("model")
    (app / "desktop").mkdir()
    (app / "desktop" / "stale.js").write_text("old")
    (app / "VERSION").write_text("0.29.0\n")
    (app / "models.json").write_text(json.dumps(
        {"models": {"depth": {"repo": "old/depth"}}}))
    src = tmp_path / "AMVFX-main"
    (src / "desktop").mkdir(parents=True)
    (src / "desktop" / "main.js").write_text("new")
    (src / "amvfx").mkdir()
    (src / "amvfx" / "__init__.py").write_text("")
    (src / "VERSION").write_text("0.30.0\n")
    for core in ("app.py", "launch_amvfx.py", "requirements.txt"):
        (src / core).write_text("# core\n")
    (src / "installer").mkdir()
    (src / "installer" / "install.py").write_text("# core\n")
    (src / "models.json").write_text(json.dumps(
        {"models": {"depth": {"repo": "new/depth"}}}))
    archive = tmp_path / "update.zip"
    with zipfile.ZipFile(archive, "w") as z:
        for root, _dirs, files in os.walk(src):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, tmp_path))
    logs = []
    version = updater.apply_update(str(app), source=str(archive),
                                   log=logs.append)
    assert version == "0.30.0"
    assert (app / ".venv" / "keep.txt").exists()
    assert (app / "models" / "keep.bin").exists()
    assert (app / "desktop" / "main.js").read_text() == "new"
    assert not (app / "desktop" / "stale.js").exists()
    assert any("Model replaced" in line for line in logs)


def test_api_status_settings_and_toggle(user_dir):
    code, payload = desktop_api.handle("GET", "/api/status")
    assert code == 200 and payload["presets"]
    code, payload = desktop_api.handle(
        "POST", "/api/settings", {"theme": "neon"})
    assert payload["settings"]["theme"] == "neon"
    code, payload = desktop_api.handle(
        "POST", "/api/extension/toggle", {"id": "davinci",
                                          "enabled": False})
    davinci = [e for e in payload["extensions"]
               if e["id"] == "davinci"][0]
    assert davinci["enabled"] is False
    code, _payload = desktop_api.handle("GET", "/api/nope")
    assert code == 404


def test_davinci_dry_run(tmp_path, capsys):
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "amvfx_resolve", os.path.join(root, "DaVinci", "AMVFX_Resolve.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    job = tmp_path / "job"
    (job / "source").mkdir(parents=True)
    (job / "source" / "frame_0000.png").write_bytes(b"x")
    (job / "relit").mkdir()
    (job / "relit" / "frame_0000.png").write_bytes(b"x")
    assert module.main(str(job)) == 0
    out = capsys.readouterr().out
    assert "source" in out and "relit" in out


def test_icon_generator(tmp_path, monkeypatch):
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "make_icons", os.path.join(root, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    (tmp_path / "renderer").mkdir()
    paths = module.make_icons()
    for name in ("icon.png", "icon.ico", "favicon.ico", "favicon.png"):
        assert os.path.getsize(paths[name]) > 1000
    from PIL import Image
    assert Image.open(paths["icon.png"]).size == (1024, 1024)
    assert os.path.isfile(os.path.join(root, "desktop", "assets",
                                       "icon.svg"))


def test_async_job_progress():
    import time
    code, started = desktop_api.handle(
        "POST", "/api/job/start",
        {"kind": "preset-previews", "job_dir": "/nonexistent"})
    assert code == 202 and started["job_id"]
    for _ in range(50):
        code, job = desktop_api.handle(
            "GET", f"/api/job?id={started['job_id']}")
        if job["status"] != "running":
            break
        time.sleep(0.1)
    assert job["status"] == "error" and job["stage"].startswith("Error")
    code, _ = desktop_api.handle("GET", "/api/job?id=nope")
    assert code == 404


def test_models_library_and_discovery_shape(monkeypatch):
    from amvfx import models_library as ml
    library = ml.library()
    passes = {e["pass"] for e in library}
    assert any("depth" in p for p in passes)
    assert any("normal" in p for p in passes)
    assert any("roughness" in p for p in passes)
    assert ml.catalog_entry("depth")["wired"] is True
    monkeypatch.setattr(ml, "is_installed", lambda repo: False)
    assert [e["id"] for e in ml.missing_for_profile("lite")] == \
        ["depth", "alpha"]
    # discovery parsing without network
    import io as _io
    payload = json.dumps([{"id": "x/depth", "downloads": 5,
                           "likes": 1, "tags": ["license:mit"]}]).encode()

    class Resp:
        def read(self):
            return payload
        def __enter__(self):
            return self
        def __exit__(self, *a):
            return False
    monkeypatch.setattr(ml.urllib.request, "urlopen",
                        lambda req, timeout=20: Resp())
    results = ml.discover("depth")
    assert results[0]["repo"] == "x/depth"
    assert results[0]["license"] == "mit"


def test_export_formats(tmp_path):
    import numpy as np
    from amvfx import io_utils
    frame = np.full((48, 64, 3), 0.5, np.float32)
    for fmt, ext in [("png", ".png"), ("jpeg", ".jpg"), ("tiff", ".tif")]:
        path = io_utils.save_image(str(tmp_path / f"f{ext}"), frame, fmt)
        assert os.path.getsize(path) > 0
    seq = tmp_path / "seq"
    seq.mkdir()
    for i in range(4):
        io_utils.save_image(str(seq / f"frame_{i:04d}.png"), frame, "png")
    for container, codec in [("mp4", "h264"), ("mov", "prores"),
                             ("mkv", "h265")]:
        out = tmp_path / f"out.{container}"
        assert io_utils.encode_video(str(seq), str(out), 24,
                                     container, codec, 20)
        assert out.stat().st_size > 0


def test_player_and_models_markup():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    html = open(os.path.join(root, "desktop", "renderer",
                             "index.html")).read()
    for marker in ("gen-player", "rel-player", "gen-seek", "rel-seek",
                   "section-models", "discover-run", "gen-container",
                   "gen-imgfmt", "rel-live"):
        assert marker in html
    js = open(os.path.join(root, "desktop", "renderer", "app.js")).read()
    assert "class Player" in js and "liveRelight" in js


def test_small_icon_and_motion_customization(tmp_path, monkeypatch):
    import importlib.util
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    spec = importlib.util.spec_from_file_location(
        "make_icons2", os.path.join(root, "desktop", "make_icons.py"))
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    monkeypatch.setattr(module, "ASSETS", str(tmp_path / "assets"))
    monkeypatch.setattr(module, "RENDERER", str(tmp_path / "renderer"))
    paths = module.make_icons()
    from PIL import Image
    sizes = {s[0] for s in Image.open(paths["icon.ico"]).ico.sizes()}
    assert {16, 24, 32, 48, 64, 128, 256} <= sizes
    fav = {s[0] for s in Image.open(paths["favicon.ico"]).ico.sizes()}
    assert {16, 32, 48} <= fav
    small_svg = open(os.path.join(
        root, "desktop", "assets", "icon-small.svg")).read()
    assert "<line" not in small_svg and "<circle" not in small_svg
    assert "#ff2e63" in small_svg
    css = open(os.path.join(root, "desktop", "renderer",
                            "styles.css")).read()
    assert "prefers-reduced-motion" in css
    assert 'data-theme="sunset"' in css
    html = open(os.path.join(root, "desktop", "renderer",
                             "index.html")).read()
    assert "set-motion" in html and "data-accent" in html
    js = open(os.path.join(root, "desktop", "renderer",
                           "app.js")).read()
    assert "motionReduced" in js and "document.hidden" in js
    assert user_settings.DEFAULT_SETTINGS["motion"] == "system"


def test_fusion_nuke_layouts(tmp_path):
    from amvfx import host_layout
    job = tmp_path / "my job"
    for name in ("source", "alpha", "depth"):
        (job / name).mkdir(parents=True)
        for i in range(3):
            (job / name / f"frame_{i:04d}.png").write_bytes(b"x")
    fusion = host_layout.fusion_setting(str(job))
    assert fusion.count("= Loader") == 3
    assert "AMVFX_depth" in fusion and "frame_%04d.png" in fusion
    assert "my job" in fusion  # spaces survive, quoted
    nuke = host_layout.nuke_script(str(job))
    assert nuke.count("Read {") == 3 and "last 2" in nuke
    f_path, n_path = host_layout.write_layouts(str(job))
    assert os.path.isfile(f_path) and os.path.isfile(n_path)
    try:
        host_layout.fusion_setting(str(tmp_path / "empty"))
        raise AssertionError("empty job must raise")
    except ValueError:
        pass


def test_changelog_latest_and_archive():
    from amvfx import changelog
    data = changelog.load_changelog()
    assert data["latest"]["version"].startswith("v0.")
    assert data["archive"][-1]["version"] == "v0.1.0"
    assert len(data["archive"]) >= 35


def test_range_streaming_headers():
    # The handler must advertise range support for <video> playback.
    import inspect
    from amvfx import desktop_api
    source = inspect.getsource(desktop_api.Handler._serve_file)
    assert "Accept-Ranges" in source and "206" in source
    assert ".mkv" in source and ".mov" in source


def test_api_robustness_and_job_pruning(user_dir, tmp_path):
    import pytest as _pt
    with _pt.raises(ValueError):
        desktop_api.job_frames(str(tmp_path), "../etc")
    assert desktop_api.job_frames(str(tmp_path), "depth")["count"] == 0
    # finished-job registry is bounded
    desktop_api.JOBS.clear()
    for i in range(60):
        desktop_api.JOBS[f"old{i}"] = {"id": f"old{i}", "kind": "x",
                                       "status": "done", "percent": 100,
                                       "stage": "Done", "result": None,
                                       "error": None}
    desktop_api.start_job("bogus-kind", {})
    assert len([j for j in desktop_api.JOBS.values()
                if j["status"] in ("done", "error")]) <= 51
    desktop_api.JOBS.clear()


def test_model_catalog_expansion_verified():
    from amvfx import models_library
    by_id = {e["id"]: e for e in models_library.CATALOG}
    for mid, repo in [("depth-da3-small", "depth-anything/DA3-SMALL"),
                      ("depth-da3-mono", "depth-anything/DA3MONO-LARGE"),
                      ("lotus-depth", "jingheya/lotus-depth-d-v1-1"),
                      ("lotus-normal", "jingheya/lotus-normal-d-v1-1"),
                      ("alpha-ben2", "PramaLLC/BEN2")]:
        assert by_id[mid]["repo"] == repo
        assert by_id[mid]["wired"] is False  # discoverable, not wired
        assert "NC" not in by_id[mid]["license"]
    repos = [e["repo"] for e in models_library.CATALOG]
    assert len(repos) == len(set(repos))


def test_player_shortcuts_wired():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(root, "desktop/renderer/app.js")).read()
    assert 'document.addEventListener("keydown"' in js
    assert 'e.code === "Space"' in js
    assert "genInputTimer" in js  # typed-path preview is debounced
    html = open(os.path.join(root, "desktop/renderer/index.html")).read()
    assert 'id="models-filter"' in html


def test_settings_validation_and_atomic_write(user_dir):
    # Corrupt/hand-edited values fall back or clamp, never crash.
    saved = user_settings.save_settings({
        "theme": "bogus", "accent": "red;evil", "video_crf": 999,
        "export_fps": -5, "animations": "yes", "profile": "gpu",
        "extensions_enabled": ["not", "a", "dict"],
        "update_interval_hours": "abc"})
    assert saved["theme"] == "midnight"
    assert saved["accent"] == "#ff2e63"
    assert saved["video_crf"] == 51 and saved["export_fps"] == 0
    assert saved["animations"] is True and saved["profile"] == "gpu"
    assert saved["extensions_enabled"] == {}
    assert saved["update_interval_hours"] == 24
    # atomic write leaves no temp litter and round-trips
    assert [p.name for p in user_dir.iterdir()] == ["settings.json"]
    assert user_settings.load_settings()["profile"] == "gpu"
    # preset guards
    with pytest.raises(ValueError):
        user_settings.save_custom_preset("x" * 81, {})
    with pytest.raises(ValueError):
        user_settings.save_custom_preset("ok", "not-a-dict")
    # non-dict preset entries on disk are dropped, not crashed on
    (user_dir / "custom_presets.json").write_text(
        json.dumps({"good": {"a": 1}, "bad": 42}))
    assert user_settings.load_custom_presets() == {"good": {"a": 1}}


def test_updater_hardening(tmp_path):
    assert not updater.is_newer("0.35", "0.35.0")
    assert updater.is_newer("0.35.1", "0.35")
    assert updater.next_check_due(
        {"update_interval_hours": "abc", "last_update_check": "x"},
        10 ** 10)[0] is True
    assert updater.main(["--app-dir"]) == 2
    app = tmp_path / "AMVFX"
    (app / "amvfx").mkdir(parents=True)
    (app / "VERSION").write_text("0.1.0\n")
    (app / "app.py").write_text("# old\n")
    # zip-slip archive is rejected and the app is untouched
    evil = tmp_path / "evil.zip"
    with zipfile.ZipFile(evil, "w") as z:
        z.writestr("AMVFX-main/VERSION", "9.9.9\n")
        z.writestr("AMVFX-main/../escape.txt", "pwned")
    with pytest.raises(RuntimeError):
        updater.apply_update(str(app), source=str(evil),
                             log=lambda m: None)
    assert not (tmp_path / "escape.txt").exists()
    assert (app / "VERSION").read_text() == "0.1.0\n"
    # archive without VERSION/amvfx is rejected before any deletion
    wrong = tmp_path / "wrong.zip"
    with zipfile.ZipFile(wrong, "w") as z:
        z.writestr("AMVFX-main/readme.txt", "hi")
    with pytest.raises(RuntimeError):
        updater.apply_update(str(app), source=str(wrong),
                             log=lambda m: None)
    assert (app / "app.py").read_text() == "# old\n"
    assert not (app / ".amvfx-update-backup").exists()


def test_settings_partial_update_and_export_import(user_dir):
    user_settings.save_settings({"theme": "neon", "density": "compact"})
    code, payload = desktop_api.handle(
        "POST", "/api/settings", {"theme": "sakura"})
    assert code == 200
    # partial POST must not reset density to the default
    assert payload["settings"]["theme"] == "sakura"
    assert payload["settings"]["density"] == "compact"
    user_settings.save_custom_preset("Mine", {"cel_steps": 3})
    code, exported = desktop_api.handle("GET", "/api/settings/export")
    assert exported["settings"]["theme"] == "sakura"
    assert exported["custom_presets"] == {"Mine": {"cel_steps": 3}}
    user_settings.save_settings({"theme": "mono"})
    user_settings.delete_custom_preset("Mine")
    code, imported = desktop_api.handle(
        "POST", "/api/settings/import",
        {**exported, "custom_presets": {"Mine": {"cel_steps": 3},
                                        "bad": 42, "x" * 81: {}}})
    assert imported["settings"]["theme"] == "sakura"
    assert imported["custom_presets"] == ["Mine"]
    assert user_settings.load_custom_presets() == {"Mine": {"cel_steps": 3}}


def test_renderer_escaping_and_robustness():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    js = open(os.path.join(root, "desktop/renderer/app.js")).read()
    assert "const esc =" in js
    # untrusted text must never reach innerHTML raw
    for raw in ("${name}", "${m.repo}", "${e.description}", "${n}",
                "${entry.version}", "${i}"):
        assert raw not in js, raw
    assert "pollFails" in js            # job polling is bounded
    assert 'api("POST", "/api/settings", patch)' in js  # no clobber
    assert "if (picked)" in js          # cancelled picker keeps value
    main = open(os.path.join(root, "desktop/main.js")).read()
    assert "requestSingleInstanceLock" in main
    assert "second-instance" in main
    assert "window-all-closed killed the engine" in main


def test_api_non_dict_body_and_progress_clamp(user_dir):
    code, payload = desktop_api.handle("POST", "/api/settings", ["x"])
    assert code == 400 and "JSON object" in payload["error"]
    code, _ = desktop_api.handle("POST", "/api/settings", "theme")
    assert code == 400
    # progress fractions outside [0,1] clamp instead of >100%
    desktop_api.JOBS.clear()
    jid = desktop_api.start_job("bogus-kind", {})
    import time
    for _ in range(100):
        if desktop_api.JOBS[jid]["status"] == "error":
            break
        time.sleep(0.01)
    assert desktop_api.JOBS[jid]["percent"] <= 100
    desktop_api.JOBS.clear()
    import inspect
    assert "def do_HEAD" in inspect.getsource(desktop_api.Handler)


def test_drag_light_and_electron33_drop():
    root = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
    def read(*parts):
        return open(os.path.join(root, *parts)).read()
    html = read("desktop", "renderer", "index.html")
    assert 'id="rel-light-handle"' in html and 'id="rel-stage"' in html
    js = read("desktop", "renderer", "app.js")
    # handle drives the same sliders live relight reads
    assert "syncLightHandle" in js and "setLightFromPointer" in js
    assert 'dispatchEvent(new Event("input"))' in js
    # Electron >=32 removed File.path: drop must go through webUtils
    preload = read("desktop", "preload.js")
    assert "webUtils.getPathForFile" in preload
    assert "pathForFile" in js
    # stale live overlay + duplicate-job + escaped discovery error
    assert "relPlayer.overlay.hidden = true" in js
    assert "runningBars" in js
    assert 'Discovery failed for "${esc(q)}": ' in js and "${esc(r.error)}" in js
    css = read("desktop", "renderer", "styles.css")
    assert ".light-handle" in css and "touch-action:none" in css
