"""Transfer to AE + Library in AE (v0.254.0, WIP send).

CEP host timeline builder contract (blend-map completeness,
mirrored core, timing/blend/opacity/guide/adjustment/overlay/
light/marker tokens), CEP client library + build-timeline-comp
tokens, ScriptUI Library-lite mirror, host_detect parsers and
choice logic over fixtures, mailbox + generated .jsx fallback,
sent only on result-file confirmation, desktop API routes and
the studio Export button. JSX syntax via node --check on .js
copies (ExtendScript ES3); nothing here runs inside real AE.
"""
import json
import os
import re
import shutil
import subprocess

import pytest

from amvfx import desktop_api, host_detect, timeline

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


HOST = read("AE", "cep-extension", "host", "AMVFX_Host.jsx")
CLIENT = read("AE", "cep-extension", "client", "main.js")
INDEX = read("AE", "cep-extension", "client", "index.html")
PANEL = read("AE", "AMVFX_Panel.jsx")
APP_JS = read("desktop", "renderer", "app.js")


def core_block(text):
    begin = "/* AMVFX_TIMELINE_CORE_BEGIN */"
    end = "/* AMVFX_TIMELINE_CORE_END */"
    return text[text.index(begin):text.index(end) + len(end)]


CORE = core_block(HOST)


def make_timeline(job_dir):
    layer = timeline.new_layer
    return {
        "kind": "amvfx-timeline", "schema": 1, "name": "shot01",
        "job_dir": str(job_dir), "fps": 24.0, "frames": 48,
        "width": 1920, "height": 1080, "scene_cuts": [24],
        "layers": [
            layer("pass-alpha", "alpha", "pass", 48,
                  media="alpha", guide=True, **{"pass": "alpha"}),
            layer("source", "Source", "source", 24,
                  media="source", **{"pass": "source"}),
            layer("source-2", "Source (2)", "source", 24,
                  media="source", start_frame=24, in_frame=24,
                  blend="screen", opacity=80,
                  **{"pass": "source"}),
            layer("relight", "Relight", "relight", 48,
                  relight_settings={"lights": []}),
            layer("grade", "Grade", "adjustment", 48,
                  effects=[{"type": "blur_amount",
                            "params": {"value": 0.5}},
                           {"type": "saturation",
                            "params": {"value": 1.2}}]),
            layer("wash", "Wash", "overlay", 48, blend="overlay",
                  opacity=40,
                  overlay={"id": "wash", "source": "gradient",
                           "color": "#ff8800",
                           "color2": "#001133",
                           "gradient": "linear", "angle": 90,
                           "blend": "overlay", "opacity": 40,
                           "scale": 1.0, "x": 0.5, "y": 0.5,
                           "rotation": 0.0, "enabled": True,
                           "path": ""}),
            layer("key", "key", "light", 48,
                  light={"name": "key", "kind": "point",
                         "azimuth": 30, "elevation": 20,
                         "intensity": 1.5, "color": "#ffffff",
                         "enabled": True}),
        ],
        "lights": [], "ambient": {"color": "#8899bb",
                                  "intensity": 0.0},
        "relight_settings": {"lights": []},
        "warnings": [], "missing": [],
    }


@pytest.fixture()
def user_dir(tmp_path, monkeypatch):
    path = tmp_path / "user"
    monkeypatch.setenv("AMVFX_USER_DIR", str(path))
    return path


# ---- CEP host builder contract ------------------------------------
def test_blend_map_completeness():
    match = re.search(r"AMVFX_TL_BLEND_MODES = \{(.*?)\};",
                      CORE, re.S)
    assert match
    pairs = dict(re.findall(r'(\w+): "([A-Z_]+)"', match.group(1)))
    assert set(pairs) == set(timeline.BLEND_MODES)
    assert len(pairs) == 15
    assert pairs["normal"] == "NORMAL"
    assert pairs["linear_dodge"] == "LINEAR_DODGE"
    assert pairs["soft_light"] == "SOFT_LIGHT"
    # Named fallback when the enum member is unavailable.
    assert "BlendingMode[member]" in CORE
    assert "layer left on Normal" in CORE


def test_builder_core_mirrored_verbatim():
    assert core_block(PANEL) == CORE


def test_builder_contract_tokens():
    for token in (
            "function amvfxBuildTimeline(tl, opts)",
            "function amvfxBuildTimelineJson(json)",
            'tl.kind !== "amvfx-timeline"',
            "tl.schema !== 1",
            "app.beginUndoGroup(\"AMVFX: build timeline comp\")",
            "app.project.items.addComp(",
            "cache[key]",  # import dedupe by file path
            "amvfxTlResolveMedia",
            "escapes the job folder",
            "layer.startTime = (start - inFrame) / fps",
            "layer.inPoint = start / fps",
            "layer.outPoint = (start + dur) / fps",
            "layer.blendingMode = BlendingMode[member]",
            "ADBE Opacity",
            "setValueAtTime",
            "layer.guideLayer = spec.guide === true",
            "layer.enabled = spec.enabled !== false",
            "layer.adjustmentLayer = true",
            "app.effects",  # built-in effects probed
            "ADBE Gaussian Blur 2",
            "ADBE CurvesCustom",
            "ADBE HUE SATURATION",
            "ADBE Exposure2",
            "ADBE Glo2",
            "ADBE Tint",
            "at AE defaults",
            "comp.layers.addSolid(",
            "ADBE Ramp",
            "gradient approximated as solid",
            "opts.buildRig",
            "opts.addControls",
            "relight record only",
            "comp.markerProperty.setValueAtTime",
            "Scene cut frame ",
            "clamped to",
            "skipped",
    ):
        assert token in HOST, token
    # Light layers go through the existing rig builder and the
    # relight record through the existing controls null.
    assert "buildRig: amvfxBuildRelightRig" in HOST
    assert "addControls: amvfxRelightControls" in HOST
    # One undo group for the whole build (wrapper adds none).
    wrapper = HOST[HOST.index("function amvfxBuildTimelineJson"):]
    wrapper = wrapper[:wrapper.index("\n}\n")]
    assert "beginUndoGroup" not in wrapper


def test_effect_map_covers_named_builtins():
    for display in ("Gaussian Blur", "Curves", "Hue/Saturation",
                    "Exposure", "Glow", "Tint"):
        assert f'"{display}"' in CORE


# ---- CEP client ----------------------------------------------------
def test_client_library_and_build_tokens():
    for token in (
            "AMVFX_USER_DIR",
            'amvfxUserDir() + "/timelines"',
            "function loadTimelineLibrary()",
            "function importTimelineToAe(tl, label)",
            '"amvfxBuildTimelineJson"',
            '"Import to AE"',
            "Corrupt library entr",
            "function buildTimelineComp()",
            "amvfx_timeline.json",
            '"-m", "amvfx", "timeline", "build"',
            "runEngine(",
    ):
        assert token in CLIENT, token
    assert 'id="buildTimelineComp"' in INDEX
    assert "Build timeline comp" in INDEX
    assert 'id="timelineLibraryGrid"' in INDEX
    assert 'id="refreshTimelineLib"' in INDEX


def test_scriptui_library_lite_mirror():
    for token in (
            "Timeline Library",
            "AMVFX_USER_DIR",
            '"/timelines"',
            "Import selected timeline to AE",
            "amvfxBuildTimeline(",
            "buildRig: amvfxBuildRelightRig",
    ):
        assert token in PANEL, token


# ---- host_detect parsers / choice ----------------------------------
TASKLIST = (
    '"Image Name","PID","Session Name","Session#","Mem Usage"\r\n'
    '"System Idle Process","0","Services","0","8 K"\r\n'
    '"AfterFX.exe","12345","Console","1","2,048,576 K"\r\n'
    '"chrome.exe","999","Console","1","100,000 K"\r\n')

POWERSHELL = json.dumps([
    {"ProcessId": 111, "Name": "AfterFX.exe",
     "ExecutablePath":
         "C:\\Program Files\\Adobe\\Adobe After Effects 2025"
         "\\Support Files\\AfterFX.exe",
     "CreationDate": "2026-12-20T10:00:00"},
    {"ProcessId": 222, "Name": "AfterFX.exe",
     "ExecutablePath":
         "C:\\Program Files\\Adobe\\Adobe After Effects 2026"
         "\\Support Files\\AfterFX.exe",
     "CreationDate": "2026-12-20T12:00:00"},
    {"ProcessId": 333, "Name": "Photoshop.exe",
     "ExecutablePath": "C:\\Adobe\\Photoshop.exe",
     "CreationDate": "2026-12-20T13:00:00"},
])

PS_OUTPUT = (
    "  501 /Applications/Adobe After Effects 2025/Adobe After "
    "Effects 2025.app/Contents/MacOS/After Effects\n"
    "  502 /Applications/Google Chrome.app/Contents/MacOS/"
    "Google Chrome\n"
    "  503 /usr/bin/python3 -m amvfx\n")


def test_parse_tasklist_csv():
    rows = host_detect.parse_tasklist_csv(TASKLIST)
    assert rows == [{"pid": 12345, "name": "AfterFX.exe",
                     "exe": None, "year": None,
                     "started_at": None}]
    assert host_detect.parse_tasklist_csv("") == []
    assert host_detect.parse_tasklist_csv("garbage\n") == []


def test_parse_powershell_processes():
    rows = host_detect.parse_powershell_processes(POWERSHELL)
    assert [r["pid"] for r in rows] == [111, 222]
    assert [r["year"] for r in rows] == [2025, 2026]
    single = host_detect.parse_powershell_processes(
        json.dumps(json.loads(POWERSHELL)[0]))
    assert len(single) == 1 and single[0]["year"] == 2025
    assert host_detect.parse_powershell_processes("nope") == []


def test_parse_ps_output():
    rows = host_detect.parse_ps_output(PS_OUTPUT)
    assert len(rows) == 1
    assert rows[0]["pid"] == 501 and rows[0]["year"] == 2025
    assert rows[0]["exe"].endswith("MacOS/After Effects")


def test_installed_from_panel_dirs():
    win = host_detect.installed_from_panel_dirs([
        "C:\\Program Files\\Adobe\\Adobe After Effects 2025"
        "\\Support Files\\Scripts\\ScriptUI Panels",
        "C:\\Program Files\\Adobe\\Adobe After Effects 2026"
        "\\Support Files\\Scripts\\ScriptUI Panels",
    ], platform="win")
    assert [e["year"] for e in win] == [2026, 2025]
    assert win[0]["exe"].endswith(
        "Adobe After Effects 2026/Support Files/AfterFX.exe")
    mac = host_detect.installed_from_panel_dirs([
        "/Applications/Adobe After Effects 2025/Scripts/"
        "ScriptUI Panels"], platform="mac")
    assert mac[0]["exe"] == (
        "/Applications/Adobe After Effects 2025/Adobe After "
        "Effects 2025.app/Contents/MacOS/After Effects")


def test_choose_ae_running_recent_wins():
    installed = host_detect.installed_from_panel_dirs([
        "C:\\Program Files\\Adobe\\Adobe After Effects 2025"
        "\\Support Files\\Scripts\\ScriptUI Panels",
        "C:\\Program Files\\Adobe\\Adobe After Effects 2026"
        "\\Support Files\\Scripts\\ScriptUI Panels",
    ], platform="win")
    running = host_detect.parse_powershell_processes(POWERSHELL)
    choice = host_detect.choose_ae(installed, running)
    assert choice["running"] is True
    assert choice["target"]["year"] == 2026
    assert choice["target"]["pid"] == 222
    assert "running" in choice["reason"]


def test_choose_ae_installed_latest_and_none():
    installed = [{"year": 2024, "panel_dir": "a", "exe": None},
                 {"year": 2026, "panel_dir": "b", "exe": "x"}]
    choice = host_detect.choose_ae(installed, [])
    assert choice["running"] is False
    assert choice["target"]["year"] == 2026
    assert "not running" in choice["reason"]
    none = host_detect.choose_ae([], [])
    assert none["target"] is None
    assert "no After Effects" in none["reason"]


# ---- transfer mailbox / fallback / confirmation --------------------
def test_transfer_fallback_writes_mailbox_and_jsx(
        tmp_path, user_dir):
    tl = make_timeline(tmp_path)
    hosts = {"chosen": {"year": 2026, "exe": "AfterFX.exe"},
             "chosen_running": False,
             "reason": "After Effects 2026 is installed but "
                       "not running"}
    result = host_detect.transfer_to_ae(
        timeline=tl, app_dir=ROOT, hosts=hosts)
    assert result["sent"] is False
    assert "not running" in result["reason"]
    assert result["instructions"]
    mailbox = json.loads(open(result["mailbox_path"]).read())
    assert mailbox["kind"] == "amvfx-transfer"
    assert mailbox["status"] == "pending"
    assert mailbox["timeline"]["name"] == "shot01"
    jsx = open(result["fallback_path"]).read()
    assert "AMVFX_TIMELINE_CORE_BEGIN" in jsx
    assert "AMVFX_RIG_CORE_BEGIN" in jsx
    assert "amvfxBuildTimeline(" in jsx
    assert '"shot01"' in jsx
    assert ".result.json" in jsx
    assert os.path.dirname(result["fallback_path"]) == \
        str(user_dir / "transfer")


def test_transfer_sent_only_on_result_confirmation(
        tmp_path, user_dir):
    tl = make_timeline(tmp_path)
    hosts = {"chosen": {"year": 2026,
                        "exe": "/fake/AfterFX.exe", "pid": 7},
             "chosen_running": True, "reason": "running"}
    calls = []

    def runner(cmd, timeout):
        calls.append(cmd)
        assert cmd[1] == "-r" and cmd[2].endswith(".jsx")
        result_path = cmd[2].replace(".jsx", ".result.json")
        with open(result_path, "w") as f:
            json.dump({"ok": True, "comp": "AMVFX_shot01_Timeline",
                       "created": 7, "skipped": [],
                       "notes": ["1 scene-cut marker(s) placed"]},
                      f)

    result = host_detect.transfer_to_ae(
        timeline=tl, app_dir=ROOT, hosts=hosts, runner=runner,
        timeout=5, poll_interval=0.01)
    assert result["sent"] is True
    assert result["comp"] == "AMVFX_shot01_Timeline"
    assert calls and calls[0][0] == "/fake/AfterFX.exe"
    mailbox = json.loads(open(result["mailbox_path"]).read())
    assert mailbox["status"] == "sent"


def test_transfer_no_confirmation_is_not_sent(
        tmp_path, user_dir):
    tl = make_timeline(tmp_path)
    hosts = {"chosen": {"year": 2026,
                        "exe": "/fake/AfterFX.exe", "pid": 7},
             "chosen_running": True, "reason": "running"}
    result = host_detect.transfer_to_ae(
        timeline=tl, app_dir=ROOT, hosts=hosts,
        runner=lambda cmd, timeout: None,
        timeout=0.05, poll_interval=0.01)
    assert result["sent"] is False
    assert "no result file confirmed" in result["reason"]
    assert os.path.isfile(result["fallback_path"])


def test_transfer_build_failure_result_is_not_sent(
        tmp_path, user_dir):
    tl = make_timeline(tmp_path)
    hosts = {"chosen": {"year": 2026,
                        "exe": "/fake/AfterFX.exe", "pid": 7},
             "chosen_running": True, "reason": "running"}

    def runner(cmd, timeout):
        with open(cmd[2].replace(".jsx", ".result.json"),
                  "w") as f:
            json.dump({"ok": False, "error": "boom"}, f)

    result = host_detect.transfer_to_ae(
        timeline=tl, app_dir=ROOT, hosts=hosts, runner=runner,
        timeout=5, poll_interval=0.01)
    assert result["sent"] is False
    assert "boom" in result["reason"]


def test_transfer_rejects_invalid_timeline(tmp_path, user_dir):
    with pytest.raises(ValueError, match="invalid timeline"):
        host_detect.transfer_to_ae(
            timeline={"kind": "nope"}, app_dir=ROOT, hosts={})


# ---- desktop API + studio button -----------------------------------
def test_api_hosts_and_transfer_routes(tmp_path, user_dir,
                                       monkeypatch):
    monkeypatch.setattr(
        host_detect, "detect_hosts",
        lambda runner=None: {
            "installed": [], "running": [], "chosen": None,
            "chosen_running": False,
            "reason": "no After Effects install detected",
            "platform": "test"})
    code, payload = desktop_api.handle("GET", "/api/hosts")
    assert code == 200 and payload["chosen"] is None
    assert "no After Effects" in payload["reason"]

    tl = make_timeline(tmp_path)
    code, payload = desktop_api.handle(
        "POST", "/api/transfer/ae", {"timeline": tl})
    assert code == 200
    assert payload["sent"] is False
    assert os.path.isfile(payload["fallback_path"])
    assert payload["instructions"]

    code, payload = desktop_api.handle(
        "POST", "/api/transfer/ae", {})
    assert code == 400 and "timeline" in payload["error"]


def test_studio_export_send_button_wip():
    assert "Send to After Effects (WIP)" in APP_JS
    assert 'id=\\"rel-send-ae\\"' in APP_JS
    assert '"/api/transfer/ae"' in APP_JS
    assert "never claims sent without" in APP_JS
    assert 'groupBody("export", "Export")' in APP_JS


# ---- syntax + version ----------------------------------------------
@pytest.mark.skipif(not shutil.which("node"),
                    reason="node not available")
def test_jsx_and_client_syntax(tmp_path, user_dir):
    for name, text in (("host", HOST), ("panel", PANEL),
                       ("client", CLIENT), ("app", APP_JS)):
        path = tmp_path / f"{name}.js"
        path.write_text(text)
        subprocess.run(["node", "--check", str(path)],
                       check=True, capture_output=True)
    # The generated standalone transfer script parses too.
    tl = make_timeline(tmp_path)
    jsx = host_detect.generate_transfer_jsx(
        tl, str(tmp_path / "x.result.json"), ROOT)
    path = tmp_path / "transfer.js"
    path.write_text(jsx)
    subprocess.run(["node", "--check", str(path)],
                   check=True, capture_output=True)


def test_version_0_254_0_everywhere():
    assert read("VERSION").strip() == "0.283.0"
    from amvfx import __version__
    assert __version__ == "0.283.0"
    for rel in ("desktop/package.json",
                "AE/cep-extension/CSXS/manifest.xml",
                "DaVinci/AMVFX_Resolve.py",
                "Blender Export/amvfx_blender_export/"
                "blender_manifest.toml"):
        assert "0.283.0" in read(*rel.split("/")), rel
    assert "(0, 283, 0)" in read(
        "Blender Export", "amvfx_blender_export", "__init__.py")
    assert "## v0.254.0" in read("CHANGELOG.md")
