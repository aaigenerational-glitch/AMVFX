"""Model library: catalog, install state, verified installs, discovery.

The Models tab shows every model AMVFX can use (wired into the
pipeline) plus discoverable candidates for each pass. Installing a
model verifies the Hugging Face repo exists first, then downloads it
into the local HF cache with progress. Generating auto-installs any
missing model for the chosen profile (and the GPU Python deps when
the GPU profile is picked on a lite install), so "GPU" never just
fails because only requirements-lite was installed.
"""
import json
import math
import os
import re
import subprocess
import sys
import urllib.parse
import urllib.request

# pass -> candidate models. wired=True means the pipeline uses it today;
# others are discoverable/installable for evaluation and future wiring.
CATALOG = [
    {"id": "depth", "pass": "depth", "name": "Depth Anything V2 Small (ONNX)",
     "repo": "onnx-community/depth-anything-v2-small", "profile": "lite",
     "license": "Apache-2.0", "wired": True, "media": "video+image",
     "notes": "Default depth, CPU-friendly."},
    {"id": "depth-base", "pass": "depth", "name": "Depth Anything V2 Base",
     "repo": "depth-anything/Depth-Anything-V2-Base-hf", "profile": "gpu",
     "license": "CC-BY-NC-4.0 (non-commercial)", "wired": False,
     "media": "video+image", "notes": "Sharper depth; non-commercial licence."},
    {"id": "depth-video", "pass": "depth", "name": "Video Depth Anything (Small)",
     "repo": "depth-anything/Video-Depth-Anything-Small", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video",
     "notes": "Temporally consistent video depth."},
    {"id": "moge2", "pass": "depth+normal", "name": "MoGe-2 ViT-S (metric depth+normal)",
     "repo": "Ruicheng/moge-2-vits-normal", "profile": "gpu",
     "license": "MIT", "wired": True, "media": "image",
     "notes": "Metric geometry; optional moge package."},
    {"id": "alpha", "pass": "alpha", "name": "BiRefNet 512 (ONNX)",
     "repo": "onnx-community/BiRefNet_512x512-ONNX", "profile": "lite",
     "license": "MIT", "wired": True, "media": "video+image",
     "notes": "Default matte/cutout."},
    {"id": "alpha-quality", "pass": "alpha", "name": "BiRefNet 1024 (ONNX)",
     "repo": "onnx-community/BiRefNet-ONNX", "profile": "gpu",
     "license": "MIT", "wired": True, "media": "video+image",
     "notes": "High-quality matte (--alpha-quality)."},
    {"id": "normals", "pass": "normal", "name": "Marigold Normals v1.1",
     "repo": "prs-eth/marigold-normals-v1-1", "profile": "gpu",
     "license": "CreativeML Open RAIL++-M", "wired": True,
     "media": "video+image", "notes": "Model normals (GPU profile)."},
    {"id": "iid", "pass": "basecolor+roughness+metallic",
     "name": "Marigold IID Appearance v1.1",
     "repo": "prs-eth/marigold-iid-appearance-v1-1", "profile": "gpu",
     "license": "CreativeML Open RAIL++-M", "wired": True,
     "media": "video+image",
     "notes": "Base color / roughness / metallic (GPU profile)."},
    {"id": "depth-da3-small", "pass": "depth",
     "name": "Depth Anything 3 Small",
     "repo": "depth-anything/DA3-SMALL", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "video+image",
     "notes": "DA3 any-view small; Apache-2.0 (Large/Giant are CC-BY-NC - not listed). Verified 2026-12-10."},
    {"id": "depth-da3-mono", "pass": "depth",
     "name": "Depth Anything 3 Mono Large",
     "repo": "depth-anything/DA3MONO-LARGE", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Single-image DA3 depth, Apache-2.0 weights. Verified 2026-12-10."},
    {"id": "lotus-depth", "pass": "depth", "name": "Lotus Depth D v1.1",
     "repo": "jingheya/lotus-depth-d-v1-1", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Diffusion dense-prediction depth (single-step). Verified 2026-12-10."},
    {"id": "lotus-normal", "pass": "normal", "name": "Lotus Normal D v1.1",
     "repo": "jingheya/lotus-normal-d-v1-1", "profile": "gpu",
     "license": "Apache-2.0", "wired": False, "media": "image",
     "notes": "Aligned surface normals; Apache-2.0 alternative to Marigold RAIL. Verified 2026-12-10."},
    {"id": "alpha-ben2", "pass": "alpha", "name": "BEN2 Base (hair matting)",
     "repo": "PramaLLC/BEN2", "profile": "gpu",
     "license": "MIT (base model)", "wired": False, "media": "video+image",
     "notes": "Confidence-guided matting, strong hair edges. BEN3 skipped: DINOv3-derived weights add third-party terms. Verified 2026-12-10."},
    {"id": "normalcrafter", "pass": "normal", "name": "NormalCrafter",
     "repo": "Yanrui95/NormalCrafter", "profile": "gpu",
     "license": "MIT (repo)", "wired": True, "media": "video",
     "notes": "Video normals, ~20GB VRAM, GPU-only."},
]

PROFILE_MODELS = {
    "lite": ["depth", "alpha"],
    "gpu": ["depth", "alpha", "alpha-quality", "normals", "iid"],
}
GPU_DEPS = ["torch", "diffusers", "transformers", "accelerate",
            "safetensors"]


def catalog_entry(model_id):
    for entry in CATALOG:
        if entry["id"] == model_id:
            return entry
    return None


def hf_cache_dir():
    return (os.environ.get("HF_HUB_CACHE")
            or os.path.join(os.environ.get("HF_HOME")
                            or os.path.join(os.path.expanduser("~"),
                                            ".cache", "huggingface"),
                            "hub"))


_REPO_SEGMENT = r"[A-Za-z0-9][A-Za-z0-9._-]{0,95}"
_REPO_RE = re.compile(rf"^{_REPO_SEGMENT}(/{_REPO_SEGMENT})?$")


def validate_repo_id(repo):
    """A Hugging Face repo id: ``owner/name`` (or a legacy bare name).

    Anything else - spaces, ``..``, extra slashes, a URL - is rejected
    before it can reach a filesystem path or an API URL.
    """
    repo = str(repo or "").strip()
    if not _REPO_RE.match(repo) or ".." in repo:
        raise ValueError(
            f"bad model repo {repo!r} - expected a Hugging Face "
            "repo id like 'owner/model-name'")
    return repo


def _count(value):
    """A non-negative finite count from an API payload, else None."""
    if isinstance(value, bool) or not isinstance(value, (int, float)):
        return None
    if not math.isfinite(value) or value < 0:
        return None
    return int(value)


def is_installed(repo):
    try:
        repo = validate_repo_id(repo)
    except ValueError:
        return False
    folder = os.path.join(hf_cache_dir(),
                          "models--" + repo.replace("/", "--"))
    snapshots = os.path.join(folder, "snapshots")
    if not os.path.isdir(snapshots):
        return False
    for root, _dirs, files in os.walk(snapshots):
        for name in files:
            if name.endswith((".incomplete", ".lock")):
                continue  # a partial download is not an install
            path = os.path.join(root, name)
            try:
                # isfile follows symlinks: a snapshot link whose blob
                # was deleted (or a zero-byte placeholder) is broken,
                # not installed - generating would fail on it.
                if os.path.isfile(path) and os.path.getsize(path) > 0:
                    return True
            except OSError:
                continue
    return False


def library():
    out = []
    for entry in CATALOG:
        item = dict(entry)
        item["installed"] = is_installed(entry["repo"])
        out.append(item)
    return out


def verify_repo(repo, timeout=20):
    """Check the HF repo exists and is downloadable before installing."""
    repo = validate_repo_id(repo)
    url = "https://huggingface.co/api/models/" + urllib.parse.quote(
        repo, safe="/")
    req = urllib.request.Request(url, headers={"User-Agent": "AMVFX"})
    try:
        with urllib.request.urlopen(req, timeout=timeout) as resp:
            data = json.loads(resp.read().decode("utf-8", "replace"))
    except Exception as exc:
        raise RuntimeError(f"model repo {repo} not reachable: {exc}")
    if not isinstance(data, dict):
        raise RuntimeError(
            f"model repo {repo}: unexpected Hugging Face response")
    if data.get("gated"):
        raise RuntimeError(
            f"{repo} is gated on Hugging Face - accept its licence "
            "there and sign in (huggingface-cli login) first.")
    raw_siblings = data.get("siblings")
    siblings = [item["rfilename"] for item in raw_siblings
                if isinstance(item, dict)
                and isinstance(item.get("rfilename"), str)] \
        if isinstance(raw_siblings, list) else []
    card = data.get("cardData")
    return {"repo": repo, "files": siblings,
            "downloads": _count(data.get("downloads")),
            "license": card.get("license")
            if isinstance(card, dict) else None}


def install_model(model_id_or_repo, progress=None):
    entry = catalog_entry(model_id_or_repo)
    repo = entry["repo"] if entry else validate_repo_id(model_id_or_repo)
    if progress:
        progress(f"Verifying {repo} on Hugging Face…", 0.05)
    info = verify_repo(repo)
    if is_installed(repo):
        if progress:
            progress(f"{repo} already installed", 1.0)
        return {"repo": repo, "installed": True, "already": True}
    if progress:
        progress(f"Downloading {repo} ({len(info['files'])} files)…", 0.2)
    from huggingface_hub import snapshot_download
    path = snapshot_download(repo)
    if progress:
        progress(f"Installed {repo}", 1.0)
    return {"repo": repo, "installed": True, "path": path}


def missing_for_profile(profile):
    if profile not in PROFILE_MODELS:
        raise ValueError(
            f"unknown profile {profile!r} - expected one of "
            + ", ".join(sorted(PROFILE_MODELS)))
    return [catalog_entry(mid) for mid in PROFILE_MODELS[profile]
            if not is_installed(catalog_entry(mid)["repo"])]


def gpu_deps_missing():
    missing = []
    for dep in GPU_DEPS:
        try:
            __import__(dep)
        except Exception:
            missing.append(dep)
    return missing


def ensure_gpu_deps(progress=None):
    """Lite install + GPU profile: install torch/diffusers into the venv."""
    missing = gpu_deps_missing()
    if not missing:
        return {"installed": [], "already": True}
    if progress:
        progress("Installing GPU dependencies into the venv: "
                 + ", ".join(missing) + " (one-time, large download)…",
                 0.1)
    req = os.path.join(os.path.dirname(os.path.dirname(
        os.path.abspath(__file__))), "requirements.txt")
    cmd = [sys.executable, "-m", "pip", "install", "-r", req]
    proc = subprocess.run(cmd, capture_output=True, text=True)
    if proc.returncode != 0:
        raise RuntimeError(
            "GPU dependency install failed. Run manually: "
            f"{' '.join(cmd)}\n{proc.stderr[-800:]}")
    if progress:
        progress("GPU dependencies installed", 0.5)
    return {"installed": missing}


def ensure_profile_ready(profile, progress=None):
    """Auto-install everything a generate needs before it starts."""
    if profile == "gpu":
        ensure_gpu_deps(progress)
    missing = missing_for_profile(profile)
    total = max(1, len(missing))
    for i, entry in enumerate(missing):
        if progress:
            progress(f"Installing model {i + 1}/{total}: "
                     f"{entry['name']}…", 0.05 + 0.2 * i / total)
        base = 0.05 + 0.2 * i / total
        install_model(
            entry["id"],
            progress=(lambda msg, frac, base=base: progress(
                msg, base + 0.2 * frac / total)) if progress else None)
    return {"profile": profile,
            "installed_now": [e["id"] for e in missing]}


def discover(query, limit=20, timeout=20):
    """Online discovery: search Hugging Face for workable pass models."""
    terms = {
        "depth": "depth anything 3", "normal": "lotus normal",
        "ao": "ambient occlusion", "basecolor": "marigold intrinsic",
        "roughness": "marigold iid", "alpha": "birefnet ben2",
        "specular": "marigold iid", "metallic": "marigold iid",
    }
    if isinstance(limit, bool):
        raise ValueError(f"bad discovery limit {limit!r}")
    try:
        limit = int(limit)
    except (TypeError, ValueError):
        raise ValueError(f"bad discovery limit {limit!r}") from None
    limit = max(1, min(limit, 100))
    query = str(query or "").strip() or "depth"
    search = terms.get(query.lower(), query)
    url = ("https://huggingface.co/api/models?search="
           + urllib.parse.quote(search)
           + f"&limit={limit}&sort=downloads&direction=-1")
    req = urllib.request.Request(url, headers={"User-Agent": "AMVFX"})
    with urllib.request.urlopen(req, timeout=timeout) as resp:
        data = json.loads(resp.read().decode("utf-8", "replace"))
    if not isinstance(data, list):
        raise RuntimeError("unexpected Hugging Face discovery response")
    known = {e["repo"] for e in CATALOG}
    out = []
    for item in data:
        if not isinstance(item, dict):
            continue
        try:
            repo = validate_repo_id(item.get("id", ""))
        except ValueError:
            continue  # not an installable repo id; never offer it
        tags = item.get("tags")
        out.append({
            "repo": repo,
            "downloads": _count(item.get("downloads")),
            "likes": _count(item.get("likes")),
            "pipeline_tag": item.get("pipeline_tag")
            if isinstance(item.get("pipeline_tag"), str) else None,
            "license": next((t.split(":", 1)[1] for t in tags
                             if isinstance(t, str)
                             and t.startswith("license:")), None)
            if isinstance(tags, list) else None,
            "gated": bool(item.get("gated")),
            "installed": is_installed(repo),
            "in_library": repo in known,
        })
    out.sort(key=lambda item: item["downloads"] or 0, reverse=True)
    return out
