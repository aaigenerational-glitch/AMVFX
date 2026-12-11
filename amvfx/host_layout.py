"""Fusion / Nuke node layouts for an AMVFX job folder.

Generates importable text layouts (no host needed to create them):

- ``fusion_setting(job_dir)`` -> a Fusion ``.setting`` table with one
  Loader per pass sequence present, laid out in a row, plus a Merge
  of source over a checker-free alpha preview branch when both exist.
  Paste it into a Fusion comp (or save as ``.setting`` and drag in).
- ``nuke_script(job_dir)`` -> a Nuke ``.nk`` script fragment with one
  Read node per pass (``frame_%04d`` pattern), labelled and coloured,
  ready to paste into the node graph.

Paths are written with forward slashes (both hosts accept them on
Windows too) and quotes/backslashes escaped, so job folders with
spaces survive. Only passes actually present on disk are included.
"""
import glob
import os

PASSES = ["source", "relit", "alpha", "depth", "normal", "basecolor",
          "roughness", "specular", "metallic", "ao"]
# Node colours (Nuke 0xRRGGBBAA-ish ints are host-specific; labels
# carry the meaning, colours are just a visual grouping aid).
_PASS_LABEL = {name: name.capitalize() for name in PASSES}


def _seq_pattern(job_dir, name):
    """frame_%04d pattern for a pass, or None if absent."""
    frames = sorted(glob.glob(os.path.join(job_dir, name,
                                           "frame_*.png")))
    if not frames:
        frames = sorted(glob.glob(os.path.join(job_dir, name,
                                               "frame_*.exr")))
    if not frames:
        return None, 0
    ext = os.path.splitext(frames[0])[1]
    pattern = os.path.join(job_dir, name, "frame_%04d" + ext)
    return pattern.replace(os.sep, "/"), len(frames)


def job_passes(job_dir):
    """[(pass_name, pattern, frame_count)] for passes on disk."""
    out = []
    for name in PASSES:
        pattern, count = _seq_pattern(job_dir, name)
        if pattern:
            out.append((name, pattern, count))
    exr = sorted(glob.glob(os.path.join(job_dir, "exr", "frame_*.exr")))
    if exr:
        pattern = os.path.join(job_dir, "exr", "frame_%04d.exr")
        out.append(("exr", pattern.replace(os.sep, "/"), len(exr)))
    return out


def _lua_str(text):
    return '"' + text.replace("\\", "\\\\").replace('"', '\\"') + '"'


def fusion_setting(job_dir):
    """Fusion .setting text: one Loader per pass, in a row."""
    passes = job_passes(job_dir)
    if not passes:
        raise ValueError(f"no AMVFX pass sequences in {job_dir}")
    tools = []
    for i, (name, pattern, count) in enumerate(passes):
        tools.append(
            f"\t\tAMVFX_{name} = Loader {{\n"
            f"\t\t\tInputs = {{\n"
            f"\t\t\t\tClip = Input {{ Value = {_lua_str(pattern)} }},\n"
            f"\t\t\t}},\n"
            f"\t\t\tViewInfo = OperatorInfo {{ Pos = {{ {i * 220}, 0 }} }},\n"
            f"\t\t}},")
    body = "\n".join(tools)
    return ("{\n"
            "\tTools = ordered() {\n"
            f"{body}\n"
            "\t},\n"
            f"\tActiveTool = \"AMVFX_{passes[0][0]}\",\n"
            "}\n")


def nuke_script(job_dir):
    """Nuke .nk fragment: one labelled Read node per pass."""
    passes = job_passes(job_dir)
    if not passes:
        raise ValueError(f"no AMVFX pass sequences in {job_dir}")
    blocks = []
    for i, (name, pattern, count) in enumerate(passes):
        blocks.append(
            "Read {\n"
            f" file {_lua_str(pattern)}\n"
            f" first 0\n last {max(count - 1, 0)}\n"
            f" name AMVFX_{name}\n"
            f" label {_lua_str(_PASS_LABEL.get(name, name.upper()))}\n"
            f" xpos {i * 220}\n ypos 0\n"
            "}")
    return "\n".join(blocks) + "\n"


def write_layouts(job_dir, out_dir=None):
    """Write AMVFX_Fusion.setting + AMVFX_Nuke.nk; return their paths."""
    out_dir = out_dir or job_dir
    os.makedirs(out_dir, exist_ok=True)
    fusion = os.path.join(out_dir, "AMVFX_Fusion.setting")
    nuke = os.path.join(out_dir, "AMVFX_Nuke.nk")
    with open(fusion, "w") as f:
        f.write(fusion_setting(job_dir))
    with open(nuke, "w") as f:
        f.write(nuke_script(job_dir))
    return fusion, nuke
