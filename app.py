"""AMVFX - Gradio app (Hugging Face Spaces entry point).

Upload an image or short video, pick a profile, get Beeble-style VFX
passes back as preview images plus a ZIP with one primary output
(image sequences by default; video/EXR via the output module).
"""
import os
import shutil
import sys
import tempfile
import zipfile

sys.path.insert(0, os.path.dirname(os.path.abspath(__file__)))

import gradio as gr

from amvfx import history, preview
from amvfx.pipeline import LITE_PASSES, run

GPU_AVAILABLE = False
try:
    import torch
    GPU_AVAILABLE = torch.cuda.is_available()
except Exception:
    pass

PROFILES = ["lite"] + (["gpu"] if GPU_AVAILABLE else [])


def format_job_note(manifest, out_dir):
    """One-line job summary for the UI: profile, frames, resolution, passes,
    exports - and the output folder, so a user can find the files on disk
    without digging through temp dirs."""
    note = (f"Profile: {manifest['profile']} - {manifest['frames']} frame(s) "
            f"at {manifest['resolution'][0]}x{manifest['resolution'][1]}. "
            f"Passes: {', '.join(manifest['passes'])}. ")
    if manifest.get("alpha_backend") == "chroma":
        # Chroma jobs key without a model and despill the source - worth
        # naming in the summary so a user can tell at a glance why the
        # alpha looks different from a BiRefNet job.
        note += "Alpha: chroma key (green/blue screen, no model). "
    exports = manifest.get("exports") or {}
    # New manifests say video_per_pass (+ container); older ones and
    # the legacy alias say mp4_per_pass. Read either, never KeyError.
    has_video = exports.get("video_per_pass",
                            exports.get("mp4_per_pass", False))
    container = str(exports.get("video_container") or "mp4").upper()
    mode = exports.get("output_mode") or (
        "video" if has_video and not exports.get("png_sequences")
        else "sequence")
    seq_fmt = str(exports.get("image_format") or "png").upper()
    primary = {"sequence": f"{seq_fmt} sequences",
               "video": f"per-pass {container}s",
               "exr": "multi-layer EXRs"}[mode]
    cuts = manifest.get("scene_cuts") or []
    if cuts:
        note += (f"Scene cuts: {len(cuts)} at frame(s) "
                 f"{', '.join(str(c) for c in cuts[:12])}. ")
    sheet = manifest.get("contact_sheet") or {}
    if isinstance(sheet, dict) and sheet.get("path"):
        note += f"Pass monitor: {sheet['path']}. "
        noted = []
        if sheet.get("missing_passes"):
            noted.append("missing: "
                         + ", ".join(sheet["missing_passes"]))
        if sheet.get("empty_passes"):
            noted.append("empty (all-zero): "
                         + ", ".join(sheet["empty_passes"]))
        if noted:
            note += "(" + "; ".join(noted) + ") "
    note += (f"ZIP contains {primary}"
             + (" plus multi-layer EXR companion."
                if exports.get("multilayer_exr") and mode != "exr"
                else "."))
    return note + f" Output folder: {out_dir}"


def process(file_obj, profile, passes, alpha_source, key_color,
            output_mode="sequence", image_format="png",
            video_container="mp4", video_codec="h264",
            exr_companion=False, progress=gr.Progress()):
    """Generate passes with the same exclusive Output Module as
    desktop/CLI/AE: image sequence OR per-pass video OR multi-layer
    EXR primary (EXR companion optional). This tab used to offer no
    output choice at all -- always the pipeline default -- and its
    progress bar was pinned at 10% for the whole job because the
    pipeline's (message, fraction) callback was flattened to a
    constant. Invalid container/codec pairs and video-from-still
    are refused before any model runs."""
    if file_obj is None:
        raise gr.Error("Upload an image or video first.")
    src = file_obj if isinstance(file_obj, str) else file_obj.name
    from amvfx import output_module
    try:
        output_module.resolve(
            src, output_mode=output_mode,
            exr_companion=bool(exr_companion),
            image_format=image_format,
            video_container=video_container, video_codec=video_codec)
    except ValueError as exc:
        raise gr.Error(str(exc))
    workdir = tempfile.mkdtemp(prefix="amvfx_")
    out_dir = os.path.join(workdir, "out")
    chosen = passes or LITE_PASSES
    alpha_backend = ("chroma" if alpha_source.startswith("Chroma key")
                     else "birefnet")
    try:
        manifest = run(
            src, out_dir, profile=profile, passes=chosen,
            alpha_backend=alpha_backend, key_color=key_color,
            max_frames=48, max_width=1024,
            output_mode=output_mode, image_format=image_format,
            video_container=video_container, video_codec=video_codec,
            exr_companion=bool(exr_companion),
            progress=lambda m, f=None: progress(
                f if f is not None else 0.1, desc=m))
    except (ValueError, RuntimeError) as exc:
        raise gr.Error(str(exc))
    # Previews: first frame of each pass, whatever the primary
    # output mode -- sequence files directly, one decoded frame
    # for per-pass video / EXR jobs (previously video/EXR jobs
    # would have shown an empty gallery).
    from amvfx import io_utils, relight
    previews = []
    for pname in manifest["passes"]:
        frame = relight.read_pass_frame(out_dir, pname, 0)
        if frame is None:
            continue
        p = os.path.join(workdir, f"preview_{pname}.png")
        io_utils.save_png(p, frame)
        previews.append((p, pname))
    zip_path = os.path.join(workdir, "amvfx_passes.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        for root, _dirs, files in os.walk(out_dir):
            for fn in files:
                full = os.path.join(root, fn)
                z.write(full, os.path.relpath(full, out_dir))
    note = format_job_note(manifest, out_dir)
    # Remember this job for the "Recent jobs" list (best-effort: a
    # history failure must never break a finished job).
    history.record_job(
        src, profile, manifest["passes"], out_dir,
        manifest["frames"], manifest["resolution"],
        zip_path=zip_path,
        output_mode=(manifest.get("exports") or {}).get(
            "output_mode", ""),
        resumed=bool(manifest.get("resumed")),
        hold_report=manifest.get("hold_report"),
        depth_convention=manifest.get("depth_convention") or "",
        scene_cuts=manifest.get("scene_cuts"),
        contact_sheet=((manifest.get("contact_sheet") or {})
                       .get("path") or "")
        if isinstance(manifest.get("contact_sheet"), dict)
        else "")
    history_md = history.format_history(history.load_history())
    # Full-size viewer defaults to the first pass; clicking a thumbnail
    # below swaps it (see gallery.select handler).
    zoom_path, zoom_label = preview.select_preview(previews, 0)
    return (previews, zoom_path, zoom_label, zip_path, note, history_md,
            out_dir, relight_preset_gallery(out_dir))


# ---------------- Anime Relight: all-passes shading ----------------
# Control order shared by the preset loader and the settings builder.
RELIGHT_LIGHTS = ("key", "fill", "rim")


def relight_settings_from_controls(values):
    """Build RelightSettings from the flat Anime Relight control values:
    per light (azimuth, elevation, intensity, colour), then ambient
    intensity/colour, exposure, cel steps/softness, normal strength,
    specular, roughness scale, AO, rim, shadow, line-art, fog."""
    from amvfx import relight
    s = relight.RelightSettings()
    vals = list(values)
    for name in RELIGHT_LIGHTS:
        az, el, inten, colour = vals[:4]
        vals = vals[4:]
        light = s.light(name)
        light.azimuth, light.elevation = float(az), float(el)
        light.intensity, light.color = float(inten), colour
        light.enabled = float(inten) > 0
    (s.ambient_intensity, s.ambient_color, s.exposure, s.cel_steps,
     s.cel_softness, s.normal_strength, s.specular_strength,
     s.roughness_scale, s.ao_strength, s.rim_strength,
     s.shadow_strength, s.lineart_preserve,
     s.fog_strength) = vals[:13]
    if len(vals) > 13:  # Look tab + depth cleanup + style
        s.contrast, s.glow_strength, s.depth_gamma, s.style = vals[13:17]
    s.cel_steps = int(s.cel_steps)
    return s


def relight_controls_from_settings(s):
    values = []
    for name in RELIGHT_LIGHTS:
        light = s.light(name)
        values += [light.azimuth, light.elevation,
                   light.intensity if light.enabled else 0.0, light.color]
    values += [s.ambient_intensity, s.ambient_color, s.exposure,
               s.cel_steps, s.cel_softness, s.normal_strength,
               s.specular_strength, s.roughness_scale, s.ao_strength,
               s.rim_strength, s.shadow_strength, s.lineart_preserve,
               s.fog_strength, s.contrast, s.glow_strength,
               s.depth_gamma, s.style]
    return values


def relight_preset_gallery(job_dir):
    """Preset thumbnails rendered on the user's OWN clip (frame 1),
    so the picker previews exactly how this clip will look."""
    from amvfx import relight
    if not job_dir or not os.path.isdir(job_dir):
        return []
    try:
        previews = relight.preset_previews(job_dir)
    except Exception:
        return []
    return [(item["path"], item["label"]) for item in previews]


def relight_preview(job_dir, *values):
    """Relight frame 1 of a job folder for the preview image."""
    from amvfx import io_utils, relight
    if not job_dir or not os.path.isdir(job_dir):
        raise gr.Error("Generate passes first (or paste a job folder).")
    # ONE frame per pass, decoded on demand: this used to decode
    # EVERY frame of EVERY pass (sequence, per-pass video or EXR
    # job alike) just to preview frame 1 -- a long job re-read the
    # whole job into memory on each preview click.
    source = relight.read_pass_frame(job_dir, "source", 0)
    if source is None:
        raise gr.Error(
            "No readable source pass in that folder (looked for a "
            "source image sequence, per-pass source video and "
            "multi-layer EXR; job format detected: "
            f"{relight.job_input_format(job_dir)}). Generate passes "
            "first, or check the folder is a complete AMVFX job.")
    passes = {}
    for name in relight.PASS_NAMES:
        if name == "source":
            continue
        frame = relight.read_pass_frame(job_dir, name, 0)
        if frame is not None:
            passes[name] = frame
    settings = relight_settings_from_controls(values)
    img, comp = relight.relight_frame(source, passes, settings,
                                      return_components=True)
    out = os.path.join(tempfile.mkdtemp(prefix="amvfx_relight_"),
                       "relit_preview.png")
    io_utils.save_png(out, img)
    note = ("Passes used: " + ", ".join(comp["used_passes"])
            + (". Derived: " + "; ".join(comp["derived"])
               if comp["derived"] else ". Full PBR pass set."))
    return out, note


def relight_render(job_dir, *values, output_mode="sequence",
                   image_format="png", video_container="mp4",
                   video_codec="h264"):
    """Relight the whole job; returns a ZIP of exactly the published
    output (image sequence OR one video, never both) + settings.

    Output Module parity with desktop/CLI/AE (v0.144.0): the Gradio
    tab used to always render a PNG sequence and ZIP only
    relit.mp4 as the video extra, so a MOV/WebM/MKV relit could
    never be produced or downloaded here. Invalid container/codec
    pairs are refused by relight_job before any frame renders.
    """
    from amvfx import relight
    if not job_dir or not os.path.isdir(job_dir):
        raise gr.Error("Generate passes first (or paste a job folder).")
    settings = relight_settings_from_controls(values)
    try:
        record = relight.relight_job(
            job_dir, settings=settings, output_mode=output_mode,
            image_format=image_format, video_container=video_container,
            video_codec=video_codec)
    except (ValueError, RuntimeError) as exc:
        raise gr.Error(str(exc))
    zip_path = os.path.join(tempfile.mkdtemp(prefix="amvfx_relight_"),
                            "amvfx_relit.zip")
    with zipfile.ZipFile(zip_path, "w", zipfile.ZIP_DEFLATED) as z:
        if record.get("relit_dir"):
            for fn in sorted(os.listdir(record["relit_dir"])):
                if fn.startswith("frame_"):
                    z.write(os.path.join(record["relit_dir"], fn),
                            os.path.join("relit", fn))
        if record.get("relit_video") and os.path.isfile(
                record["relit_video"]):
            z.write(record["relit_video"],
                    os.path.basename(record["relit_video"]))
        settings_path = os.path.join(job_dir, "relight_settings.json")
        if os.path.exists(settings_path):
            z.write(settings_path, "relight_settings.json")
    if record["output_mode"] == "video":
        produced = (f"relit.{record['video_container']} "
                    f"({record['video_codec']})")
    else:
        produced = (f"{str(record['image_format']).upper()} sequence "
                    f"in {record['relit_dir']}")
    note = (f"Relit {record['frames']} frame(s) with "
            f"{', '.join(record['used_passes'])}"
            + (f". Derived: {'; '.join(record['derived'])}"
               if record["derived"] else " (full PBR set)")
            + f". Output: {produced}."
            + ((" Warnings: " + "; ".join(record["warnings"]) + ".")
               if record.get("warnings") else ""))
    return zip_path, note

with gr.Blocks(title="AMVFX - Open-Source VFX Passes") as demo:
    gr.Markdown(
        "# AMVFX - Open-Source VFX Passes Generator\n"
        "Turn footage into **relightable VFX passes** - alpha, depth, normal, "
        "base color, roughness, metallic, specular - using only open-source "
        "models. An open alternative to Beeble's VFX Pass Generator "
        "(SwitchLight), built from Depth Anything V2, BiRefNet and Marigold.\n\n"
        "**lite** profile runs on CPU (depth, alpha, depth-derived normal, AO). "
        "**gpu** profile adds Marigold albedo / roughness / metallic / model "
        "normals and the derived specular F0 pass.\n\n"
        "Alpha source: **BiRefNet** AI matte by default, or **Chroma key** for "
        "footage shot on a green/blue screen — classic RGB-distance keying, "
        "no model, with despill on the edges.\n\n"
        "Scene planning: the Blender add-on builds a camera, ground plane, "
        "depth-layer stage, key light and motion path (dolly-in / arc / "
        "truck) from a job folder, so moves and light direction can be "
        "previewed before any keyframes are set — and the camera can then "
        "be animated along the path, aimed at the plate, over a chosen "
        "frame range, while a subject path (walk / rise / circle) plans "
        "the subject's move against the camera's — and the subject can "
        "then be animated along that path too, marker 00 travelling the "
        "move while the other markers stay as blocking reference — and "
        "the key light can then be animated along an arc of its own, "
        "sweeping across the subject while the camera and subject move, "
        "and a fill light on the opposite side — the second half of "
        "the three-point rig, half the key's strength — can then be "
        "animated along an arc of its own the other way, so the two "
        "lights move against each other and the key-to-fill ratio "
        "travels during the shot, and a back/rim light behind the "
        "subject — the third light of the rig, half the key's "
        "strength — can then be animated along an arc of its own "
        "the same way as the key, so the edge light stays on the "
        "key side while the fill moves against both, and a "
        "background light low in front of the plate — the fourth "
        "light of the four-point rig, a wash aimed at the backdrop, "
        "a third of the key's strength — can then be animated along "
        "an arc of its own the other way to the key, so the backdrop "
        "wash travels against the key while the rim stays on the key "
        "side, and the lights, the camera and the subject all play "
        "in the same timeline — and a practical lamp can stand on "
        "the ground plane in front of the plate, a lamp the camera "
        "can see with a warm Point light inside its shade, so the "
        "backdrop wash has a visible source in frame, and the lamp "
        "can then be animated along a floor arc of its own with the "
        "wash, so the visible source travels with the light it "
        "motivates, and a second background wash from the other side "
        "of the stage — behind the plate, the same strength as the "
        "first wash — can then be animated along an arc of its own "
        "the other way to the first wash, so the two washes cross "
        "each other while the key and the back wash move the same "
        "way — and each wash can take a gel colour from the panel, "
        "the Sun and its direction arrow taking the same gel, so "
        "the colour-split background is planned, not fixed — green "
        "on the first wash and magenta on the second by default — "
        "and the key, fill and rim lights can take gels the same "
        "way, the Sun and its direction arrow taking the same gel, "
        "so the warm-key / cool-fill split is planned, not fixed — "
        "pale warm on the key, pale cool on the fill and orange on "
        "the rim by default, the key's gel kept light so skin tones "
        "stay believable — and the whole rig can be set from one of "
        "three named lighting presets in the panel, Interview / "
        "Music video / Noir, one click setting all five lights' "
        "azimuth, elevation, strength and gel, so an editor starts "
        "from a known look instead of dialling each light — and a "
        "second practical lamp can stand on the ground plane "
        "behind the plate, the same lamp built twice, so the back "
        "wash has a visible source in frame too, and the two lamps "
        "straddle the plate the way the two washes straddle the "
        "backdrop, and the second lamp can then be animated along "
        "a floor arc of its own with the back wash, right-to-left "
        "with the key and against the first lamp, so the two lamps "
        "cross while the visible sources travel with the lights "
        "they motivate — and each practical lamp can take a gel "
        "colour from the panel, the bulb and its Point light taking "
        "the same gel, so the two lamps can sit at opposite colour "
        "temperatures — warm tungsten on the first lamp and a cool "
        "daylight bulb on the second by recommendation, warm "
        "tungsten on both by default — and the three named lighting "
        "presets set the lamps' gels and strengths too, Interview "
        "keeping tungsten + tungsten, Music video taking them warm "
        "+ saturated, Noir dropping them to a dim warm bulb, so a "
        "preset that sets a look sets the whole look, lamps "
        "included — and a rig master dimmer rides the whole "
        "rig's exposure from one slider, scaling all five Suns "
        "and both lamps together so the ratios survive — and the "
        "Anime Relight panel below shades the plate itself with "
        "ALL the passes, not depth alone: normal-map cel diffuse, "
        "basecolor albedo, roughness/metallic/specular GGX "
        "highlights, AO grounding, alpha background protection "
        "and depth cast shadows, with presets and per-light "
        "settings shared with the After Effects panel.")
    with gr.Row():
        inp = gr.File(label="Image or video", file_types=["image", "video"])
        with gr.Column():
            with gr.Accordion("Pass options", open=True):
                profile = gr.Radio(PROFILES, value="lite", label="Profile")
                alpha_source = gr.Radio(
                    ["BiRefNet (AI matte)", "Chroma key (green/blue screen)"],
                    value="BiRefNet (AI matte)", label="Alpha source")
                key_color = gr.Dropdown(
                    ["green", "blue"], value="green",
                    label="Key colour (chroma key only)")
                passes = gr.CheckboxGroup(
                    choices=["source", "alpha", "depth", "normal", "basecolor",
                             "roughness", "metallic", "specular", "ao"],
                    value=["source", "alpha", "depth", "normal"],
                    label="Passes (gpu profile needed for basecolor/roughness/metallic/specular)")
            with gr.Accordion("Output format", open=False):
                with gr.Row():
                    gen_output_mode = gr.Dropdown(
                        choices=[("Image sequence", "sequence"),
                                 ("Video per pass (one file each)", "video"),
                                 ("Multi-layer EXR", "exr")],
                        value="sequence",
                        label="Output (sequence OR video OR EXR)")
                    gen_image_format = gr.Dropdown(
                        choices=[("PNG", "png"),
                                 ("JPEG (lossy, no alpha)", "jpeg"),
                                 ("TIFF 16-bit", "tiff")],
                        value="png", label="Sequence format")
                with gr.Row():
                    gen_container = gr.Dropdown(
                        choices=["mp4", "mov", "mkv", "webm"], value="mp4",
                        label="Video container")
                    gen_codec = gr.Dropdown(
                        choices=["h264", "h265", "prores", "vp9"],
                        value="h264",
                        label="Video codec (ProRes=MOV, VP9=WebM/MKV)")
                    gen_exr_companion = gr.Checkbox(
                        value=False,
                        label="Also write multi-layer EXR companion")
            btn = gr.Button("Generate passes", variant="primary")
    gallery = gr.Gallery(
        label="Pass previews (frame 1) — click a thumbnail to zoom",
        columns=4, allow_preview=True,
        buttons=["download", "download_all"])
    # Persistent full-size viewer: clicking a thumbnail above swaps
    # this to that pass at full resolution (the gallery's own lightbox
    # is transient). The full ZIP download is below; the gallery
    # lightbox also offers a per-image download button.
    zoom = gr.Image(label="Selected pass (full size)")
    zoom_name = gr.Textbox(label="Zoomed pass", interactive=False,
                           value="No preview selected")

    def _on_preview_select(previews, evt: gr.SelectData):
        return preview.select_preview(previews, evt.index)

    gallery.select(_on_preview_select, [gallery], [zoom, zoom_name])

    zip_out = gr.File(label="All passes (ZIP)")
    note_out = gr.Textbox(label="Job summary", interactive=False)

    # ---------------- Recent jobs: remember what was run ----------------
    def _refresh_history():
        return history.format_history(history.load_history())

    def _clear_history():
        history.clear_history()
        return history.format_history([])

    with gr.Accordion("Recent jobs", open=False):
        gr.Markdown("Recent generation jobs on this machine - input, "
                    "profile, passes and output folder. Stored in "
                    "~/.amvfx/history.json; app updates never wipe it.")
        history_md = gr.Markdown(_refresh_history())
        with gr.Row():
            refresh_btn = gr.Button("Refresh")
            clear_btn = gr.Button("Clear history")
        refresh_btn.click(_refresh_history, None, history_md)
        clear_btn.click(_clear_history, None, history_md)

    # ---------------- Anime Relight (all passes, not depth alone) ----
    from amvfx import relight as _relight
    with gr.Accordion("Anime Relight - shade with ALL passes "
                      "(normal/basecolor/roughness/metallic/specular/"
                      "ao/alpha/depth)", open=False):
        gr.Markdown(
            "Generate passes above (gpu profile for the full PBR set), "
            "then relight here: point lights with depth falloff + cast "
            "shadows, wrapped/cel diffuse from the **normal** pass, "
            "albedo from **basecolor**, GGX highlights from "
            "**roughness/metallic/specular**, grounding from **ao**, "
            "background protection from **alpha**, line art preserved. "
            "The same settings render in After Effects via the AMVFX "
            "panel's Anime Relight section. **Color Correction** "
        "(the 60-effect layer-chain studio) is desktop-app only - "
        "see the Color Correction section below.")
        relight_dir = gr.Textbox(
            label="Job folder (filled in when you generate passes)")
        with gr.Row():
            relight_preset = gr.Dropdown(
                choices=[(_relight.preset_label(n), n)
                         for n in _relight.preset_names()],
                value="studio_anime", label="Preset")
            relight_preview_btn = gr.Button("Preview relight (frame 1)",
                                            variant="primary")
            relight_render_btn = gr.Button("Render relight sequence")
        gr.Markdown("**Presets on YOUR clip** - each thumbnail is this "
                    "clip's first frame relit with that preset. Click "
                    "one to apply it.")
        relight_preset_gallery_ui = gr.Gallery(
            label="Preset previews (your clip, frame 1)", columns=3,
            allow_preview=False)
        relight_gallery_btn = gr.Button(
            "Refresh preset previews on my clip")
        _defaults = _relight.preset_settings("studio_anime")
        relight_controls = []
        with gr.Accordion("Lights", open=True):
            for _name in RELIGHT_LIGHTS:
                _light = _defaults.light(_name)
                with gr.Row():
                    relight_controls.append(gr.Slider(
                        0, 360, value=_light.azimuth, step=1,
                        label=f"{_name} azimuth (0 front, 315 front-left)"))
                    relight_controls.append(gr.Slider(
                        -60, 90, value=_light.elevation, step=1,
                        label=f"{_name} elevation"))
                    relight_controls.append(gr.Slider(
                        0, 3, value=_light.intensity, step=0.05,
                        label=f"{_name} intensity"))
                    relight_controls.append(gr.ColorPicker(
                        value=_light.color, label=f"{_name} colour"))
        with gr.Accordion("Look & style", open=False):
            with gr.Row():
                relight_controls.append(gr.Slider(
                    0, 1, value=_defaults.ambient_intensity, step=0.01,
                    label="Ambient intensity"))
                relight_controls.append(gr.ColorPicker(
                    value=_defaults.ambient_color, label="Ambient colour"))
                relight_controls.append(gr.Slider(
                    0.2, 2.5, value=_defaults.exposure, step=0.05,
                    label="Exposure"))
                relight_controls.append(gr.Slider(
                    0, 6, value=_defaults.cel_steps, step=1,
                    label="Cel steps (0 smooth)"))
            with gr.Row():
                for _label, _val, _lo, _hi in (
                        ("Cel softness", _defaults.cel_softness, 0, 1),
                        ("Normal strength", _defaults.normal_strength, 0, 2),
                        ("Specular strength", _defaults.specular_strength, 0, 3),
                        ("Roughness scale", _defaults.roughness_scale, 0.1, 2)):
                    relight_controls.append(gr.Slider(
                        _lo, _hi, value=_val, step=0.05, label=_label))
            with gr.Row():
                for _label, _val in (
                        ("AO strength", _defaults.ao_strength),
                        ("Rim strength", _defaults.rim_strength),
                        ("Cast shadow strength", _defaults.shadow_strength),
                        ("Line-art preserve", _defaults.lineart_preserve),
                        ("Depth fog", _defaults.fog_strength)):
                    relight_controls.append(gr.Slider(
                        0, 1, value=_val, step=0.05, label=_label))
            with gr.Row():
                relight_controls.append(gr.Slider(
                    0.5, 2, value=1.0, step=0.05, label="Look: contrast"))
                relight_controls.append(gr.Slider(
                    0, 2, value=0.0, step=0.05, label="Look: glow"))
                relight_controls.append(gr.Slider(
                    0.3, 2.5, value=1.0, step=0.05,
                    label="Depth cleanup gamma (Levels)"))
                relight_controls.append(gr.Dropdown(
                    choices=["anime", "realistic"], value="anime",
                    label="Style (anime = cel bands + line art)"))
        with gr.Accordion("Relight output", open=False):
            with gr.Row():
                relight_output_mode = gr.Dropdown(
                    choices=[("Image sequence", "sequence"),
                             ("Video (one file)", "video")],
                    value="sequence",
                    label="Relight output (sequence OR video)")
                relight_image_format = gr.Dropdown(
                    choices=[("PNG", "png"), ("JPEG (lossy, no alpha)",
                                              "jpeg"),
                             ("TIFF 16-bit", "tiff")],
                    value="png", label="Sequence format")
                relight_container = gr.Dropdown(
                    choices=["mp4", "mov", "mkv", "webm"], value="mp4",
                    label="Video container")
                relight_codec = gr.Dropdown(
                    choices=["h264", "h265", "prores", "vp9"],
                    value="h264",
                    label="Video codec (ProRes=MOV, VP9=WebM/MKV)")
        relight_img = gr.Image(label="Relit preview")
        relight_zip = gr.File(label="Relit sequence (ZIP)")
        relight_note = gr.Textbox(label="Relight status",
                                  interactive=False)

        def _apply_preset(name):
            return relight_controls_from_settings(
                _relight.preset_settings(name))

        relight_preset.change(_apply_preset, [relight_preset],
                              relight_controls)
        relight_gallery_btn.click(
            relight_preset_gallery, [relight_dir],
            [relight_preset_gallery_ui])

        def _pick_preset_preview(job_dir, evt: gr.SelectData):
            names = _relight.preset_names()
            name = names[min(evt.index, len(names) - 1)]
            settings = _relight.preset_settings(name)
            values = relight_controls_from_settings(settings)
            img, note = relight_preview(job_dir, *values)
            return [name] + values + [img, f"Preset applied: "
                                      f"{_relight.preset_label(name)}. "
                                      + note]

        relight_preset_gallery_ui.select(
            _pick_preset_preview, [relight_dir],
            [relight_preset] + relight_controls
            + [relight_img, relight_note])
        relight_preview_btn.click(
            relight_preview, [relight_dir] + relight_controls,
            [relight_img, relight_note])
        def _render(job_dir, mode, fmt, container, codec, *values):
            return relight_render(
                job_dir, *values, output_mode=mode, image_format=fmt,
                video_container=container, video_codec=codec)

        relight_render_btn.click(
            _render,
            [relight_dir, relight_output_mode, relight_image_format,
             relight_container, relight_codec] + relight_controls,
            [relight_zip, relight_note])

    btn.click(process, [inp, profile, passes, alpha_source, key_color,
                        gen_output_mode, gen_image_format, gen_container,
                        gen_codec, gen_exr_companion],
              [gallery, zoom, zoom_name, zip_out, note_out, history_md,
               relight_dir, relight_preset_gallery_ui])

    # ---------------- Color Correction: desktop-only studio ----
    with gr.Accordion("Color Correction - desktop app only",
                      open=False):
        gr.Markdown(
            "The **Color Correction** studio (Magic Bullet "
            "Looks-style layer chain: 62 compound effects, 342 "
            "typed settings, looks browser, scopes, before/after "
            "preview and render/export of every frame) lives in "
            "the **desktop app**, between Stage & Looks and "
            "Presets - this Gradio fallback does not include it. "
            "Generate and relight here, then open the same job "
            "folder in the desktop app to grade it; saved stacks "
            "(effects_stack.json) can also be applied from the "
            "After Effects CEP panel's Color Correction tab. "
            "Guide: `docs/COLOR_CORRECTION.md` in the AMVFX "
            "install folder.")

    # ---------------- Updates: check + install in place ----------------
    APP_DIR = os.path.dirname(os.path.abspath(__file__))
    ON_SPACE = bool(os.environ.get("SPACE_ID"))

    def _check_updates():
        from amvfx import updater
        info = updater.check_for_update(APP_DIR)
        if info.get("error"):
            return (f"You are on v{info['current']}. Could not reach "
                    f"GitHub to check for updates.")
        if info["update_available"]:
            msg = (f"Update available: v{info['current']} -> "
                   f"v{info['latest']}. 'Update now' installs it in "
                   "place - models, venv and settings are kept - then "
                   "restart the app.")
            commits = info.get("recent_commits") or []
            if commits:
                msg += "\n\nWhat changed:\n" + "\n".join(
                    f"- {c['sha']} {c['message']}" for c in commits)
            return msg
        return f"You are up to date (v{info['current']})."

    def _apply_update():
        from amvfx import updater
        try:
            new = updater.apply_update(APP_DIR, log=lambda m: None)
        except Exception as exc:
            return f"Update failed: {exc}"
        return (f"Updated to v{new}. Close this app window/process and "
                "reopen AMVFX (desktop shortcut) to use the new version.")

    with gr.Accordion("Updates - get new features without reinstalling",
                      open=False):
        if ON_SPACE:
            gr.Markdown("This hosted copy updates itself when the "
                        "project publishes a new version. To update a "
                        "*local* install, use this panel in the app on "
                        "your own machine.")
        else:
            from amvfx import __version__ as _v
            gr.Markdown(f"Installed version: **v{_v}**. Updates come "
                        "from the AMVFX GitHub repo and install over "
                        "this folder - no reinstall, no re-download of "
                        "models.")
            with gr.Row():
                check_btn = gr.Button("Check for updates")
                update_btn = gr.Button("Update now", variant="primary")
            update_out = gr.Textbox(label="Update status",
                                    interactive=False)
            check_btn.click(_check_updates, None, update_out)
            update_btn.click(_apply_update, None, update_out)

if __name__ == "__main__":
    demo.launch()
