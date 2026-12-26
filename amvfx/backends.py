"""Model backends for AMVFX. Every backend wraps one open-source model
hosted on Hugging Face; see MODELS.md for licenses.

Lite profile (ONNX, CPU-friendly, no torch):
  - Depth  : depth-anything/Depth-Anything-V2-Small (Apache-2.0)
             via onnx-community/depth-anything-v2-small
  - Alpha  : ZhengPeng7/BiRefNet (MIT) via onnx-community/BiRefNet_lite-ONNX
             (full-quality option: onnx-community/BiRefNet-ONNX)

GPU profile (torch + diffusers, also runs slowly on CPU):
  - Albedo/Roughness/Metallic : prs-eth/marigold-iid-appearance-v1-1
  - Normal (model)            : prs-eth/marigold-normals-v1-1
  - Geometry alt (depth+normal, metric): Ruicheng/moge-2-vitl-normal
             (code MIT, weights CC-BY-NC-SA-4.0 non-commercial),
             requires the optional `moge` package from microsoft/MoGe.
"""
import numpy as np

IMAGENET_MEAN = np.array([0.485, 0.456, 0.406], dtype=np.float32)
IMAGENET_STD = np.array([0.229, 0.224, 0.225], dtype=np.float32)

# Process-wide ONNX session cache, keyed by
# (repo_id, filename, provider-names tuple, fp16 requested) ->
# (session, device_info, creation_fallback, precision_fallback).
# See _onnx_session: sessions are expensive to create and are reused
# across generate() calls in the same process. The cached device_info
# is the ACTUAL session providers / precision record from creation
# time -- a cache hit must not re-report the freshly requested
# providers as if the cached session used them. The fp16 flag is in
# the key so an FP16 job never reuses an FP32 session (or the
# reverse) while claiming the other precision.
_SESSION_CACHE = {}
# (repo_id, filename, provider) -> failure reason. A GPU provider
# that failed session creation once (driver/library mismatch) will
# fail again on every job in this process; remember it and go
# straight to the CPU session instead of re-trying (and re-failing)
# the GPU init per job. clear_session_cache() resets this too.
_PROVIDER_FAILURES = {}

# Fixed Marigold diffusion seed: same input + settings reproduce the
# same passes, and the seed is recorded in provenance/manifest.
MARIGOLD_SEED = 20261213


def _convert_fp16_graph(path):
    """FP16 copy of an ONNX graph as bytes, IO kept FP32.

    CUDA/DirectML have no runtime FP16 switch for an FP32 graph, so
    the graph itself is converted in memory. Guarded by the caller:
    a missing ``onnx`` package, an external-data graph that will not
    serialise, or a converter refusal all fall back to the FP32
    graph on the same provider with the reason named. The model file
    on disk is never modified."""
    import onnx
    from onnxruntime.transformers.float16 import \
        convert_float_to_float16
    model = onnx.load(path)
    converted = convert_float_to_float16(model, keep_io_types=True)
    return converted.SerializeToString()


def _onnx_session(repo_id: str, filename: str = None, device: str = "auto",
                  local_files_only: bool = False,
                  provider_preference: str = "auto",
                  fp16: bool = False):
    """Create (or reuse) an ONNX session on the selected device.

    Returns (session, device_info). Provider choice is truthful: the
    provider preference (auto/cuda/directml/coreml/cpu) is honoured
    when this onnxruntime build reports that provider, otherwise the
    fallback chain runs and device_info["fallback_reason"] names the
    preference, the available providers and what actually runs. If
    session creation with a GPU provider fails we retry on CPU and
    record why instead of dying or silently pretending.

    FP16 (opt-in): CoreML gets its low-precision provider option;
    CUDA/DirectML get an in-memory FP16 graph conversion (IO kept
    FP32); CPU stays FP32. Conversion/session failure retries FP32
    on the same provider first -- a broken FP16 graph must not lose
    the GPU -- and device_info["precision"] /
    ["precision_fallback_reason"] record what actually ran. No
    speedup is claimed; measure it with the benchmark.

    The cache is keyed by provider names + fp16 too, so switching
    device/preference/precision never reuses the wrong session.
    local_files_only=True (benchmark) resolves the graph from the
    local cache only and raises instead of downloading -- a speed
    measurement must never trigger a model fetch.
    """
    import onnxruntime as ort
    # CUDA ORT needs matching CUDA/cuDNN DLLs; preload_dlls (ORT
    # >=1.21) loads them from torch/NVIDIA site-packages so no
    # separate toolkit/PATH setup is needed. Guarded: DirectML/
    # CPU builds may not provide it.
    if hasattr(ort, "preload_dlls"):
        try:
            ort.preload_dlls()
        except Exception:
            pass
    from . import devices as _devices
    providers, info = _devices.select_onnx_providers(
        device, provider_preference=provider_preference, fp16=fp16)
    fp16 = bool(fp16)

    def _cached(fname, prov_names):
        hit = _SESSION_CACHE.get(
            (repo_id, fname, tuple(prov_names), fp16))
        if hit is None:
            return None
        sess, cached_info, creation_fb, precision_fb = hit
        # Requested fields are per-call; provider/precision fields
        # are the cached session's actual record. A creation-time
        # fallback (GPU init failed) outranks this call's selection
        # fallback; otherwise this call's selection fallback (e.g. a
        # preference this build lacks) is the truthful one.
        merged = dict(cached_info)
        merged["requested"] = info.get("requested", device)
        merged["provider_preference"] = info["provider_preference"]
        merged["precision_requested"] = info["precision_requested"]
        merged["fallback_reason"] = (
            creation_fb if creation_fb
            else info.get("fallback_reason"))
        merged["precision_fallback_reason"] = precision_fb
        return sess, merged

    def _remembered_failure(fname):
        if providers == [_devices.CPU_PROVIDER]:
            return None
        return _PROVIDER_FAILURES.get((repo_id, fname, providers[0]))

    def _cpu_info(reason):
        """device_info for a CPU fallback, FP16 honestly dropped."""
        out = dict(info, provider=_devices.CPU_PROVIDER,
                   device="cpu", is_gpu=False,
                   fallback_reason=reason, precision="fp32",
                   fp16_applied=False, fp16_mode="unavailable"
                   if fp16 else "none", provider_options={})
        if fp16:
            out["precision_fallback_reason"] = (
                "FP16 not applied: session fell back to "
                "CPUExecutionProvider, which runs FP32 in AMVFX")
        return out

    # Cache BEFORE any download: hf_hub_download on every job (the
    # old order) cost a network/cache round-trip even when the
    # session was already live in-process, and could fail a job
    # offline despite a perfectly good cached session. When the
    # filename is not yet known, any cached graph for this repo on
    # the same providers is the session we would rebuild anyway.
    candidates = [filename] if filename else \
        ["onnx/model.onnx", "model.onnx"]
    for cand in candidates:
        hit = _cached(cand, providers)
        if hit is not None:
            return hit
        # Remembered GPU failure + cached CPU session: serve CPU
        # with the fallback reason, no download, no GPU retry.
        reason = _remembered_failure(cand)
        if reason:
            hit = _cached(cand, [_devices.CPU_PROVIDER])
            if hit is not None:
                sess, merged = hit
                return sess, dict(
                    merged, fallback_reason=reason,
                    precision="fp32", fp16_applied=False,
                    precision_fallback_reason=(
                        "FP16 not applied: session fell back to "
                        "CPUExecutionProvider, which runs FP32 "
                        "in AMVFX" if fp16 else None))
    from huggingface_hub import hf_hub_download

    def _fetch(cand):
        # Only pass the kwarg when set: older hub builds / test
        # fakes with a (repo, filename) signature keep working.
        if local_files_only:
            return hf_hub_download(repo_id, cand,
                                   local_files_only=True)
        return hf_hub_download(repo_id, cand)

    if filename is None:
        # onnx-community exports keep the graph under onnx/
        for cand in ("onnx/model.onnx", "model.onnx"):
            try:
                filename = cand
                path = _fetch(cand)
                break
            except Exception:
                filename = None
        if filename is None:
            raise RuntimeError(f"No ONNX graph found in {repo_id}")
    else:
        path = _fetch(filename)
    hit = _cached(filename, providers)
    if hit is not None:
        return hit
    # A remembered GPU-init failure skips straight to CPU creation.
    remembered = _remembered_failure(filename)
    creation_fallback = None
    if remembered:
        creation_fallback = remembered
        info = _cpu_info(remembered)
        providers = [_devices.CPU_PROVIDER]
        hit = _cached(filename, providers)
        if hit is not None:
            sess, merged = hit
            return sess, dict(merged, fallback_reason=remembered)

    def _make_opts():
        # Memory-frugal session: the default ORT arena can balloon
        # RSS and get the process OOM-killed on small machines
        # (verified on a 7 GB VM with the 1024px BiRefNet export).
        # Graph optimisation stays ORT_ENABLE_ALL, guarded for
        # builds/fakes without the enum -- and recorded, so the
        # manifest never implies an optimisation that did not run.
        opts = ort.SessionOptions()
        _gol = getattr(ort, "GraphOptimizationLevel", None)
        applied = "default (GraphOptimizationLevel unavailable)"
        if _gol is not None:
            try:
                opts.graph_optimization_level = _gol.ORT_ENABLE_ALL
                applied = "ORT_ENABLE_ALL"
            except Exception:
                applied = "default (graph optimisation refused)"
        opts.enable_cpu_mem_arena = False
        opts.enable_mem_pattern = False
        opts.execution_mode = ort.ExecutionMode.ORT_SEQUENTIAL
        return opts, applied

    def _spec(prov_names, with_options):
        """Provider spec list: (name, options) only where options
        actually apply, plain names elsewhere (fakes and older ORT
        builds see the same shape as before v0.238.0)."""
        options = info.get("provider_options") or {}
        spec = []
        for name in prov_names:
            if with_options and options and name == info["provider"]:
                spec.append((name, dict(options)))
            else:
                spec.append(name)
        return spec

    # FP16 attempt: planned by devices.fp16_plan, downgraded here
    # with a named reason if conversion or session creation fails.
    precision_fallback = info.get("precision_fallback_reason")
    attempt_fp16 = bool(info.get("fp16_applied"))
    graph = path
    if attempt_fp16 and info.get("fp16_mode") == "graph-conversion":
        try:
            graph = _convert_fp16_graph(path)
        except Exception as exc:
            attempt_fp16 = False
            precision_fallback = (
                f"FP16 graph conversion failed ({exc}) -- running "
                f"FP32 on {info['provider']}")
    opts, graph_opt = _make_opts()
    info = dict(info, graph_optimization=graph_opt)
    try:
        sess = ort.InferenceSession(
            graph, sess_options=opts,
            providers=_spec(providers, attempt_fp16))
    except Exception as exc:
        if attempt_fp16:
            # Broken FP16 graph/options must not lose the GPU:
            # retry FP32 on the same provider before any CPU
            # fallback, and do not remember this as a provider
            # failure.
            precision_fallback = (
                f"FP16 session creation failed on "
                f"{info['provider']} ({exc}) -- retried FP32 on "
                "the same provider")
            attempt_fp16 = False
            graph = path
            try:
                sess = ort.InferenceSession(
                    graph, sess_options=opts,
                    providers=_spec(providers, False))
            except Exception as exc2:
                exc = exc2
                sess = None
        else:
            sess = None
        if sess is None:
            if providers == [_devices.CPU_PROVIDER]:
                raise
            # GPU provider present but unusable (driver/library
            # mismatch): fall back to CPU loudly, never label it
            # GPU, and remember the failure for the process.
            reason = (f"{providers[0]} session creation failed "
                      f"({exc}) — fell back to CPU")
            _PROVIDER_FAILURES[(repo_id, filename, providers[0])] = \
                reason
            creation_fallback = reason
            info = _cpu_info(reason)
            info["graph_optimization"] = graph_opt
            precision_fallback = info["precision_fallback_reason"]
            providers = [_devices.CPU_PROVIDER]
            hit = _cached(filename, providers)
            if hit is not None:
                sess, merged = hit
                return sess, dict(merged, fallback_reason=reason)
            sess = ort.InferenceSession(path, sess_options=opts,
                                        providers=providers)
    if fp16 and not attempt_fp16 and info["provider"] != \
            _devices.CPU_PROVIDER:
        info = dict(info, precision="fp32", fp16_applied=False)
    elif attempt_fp16:
        info = dict(info, precision="fp16", fp16_applied=True)
    info = dict(info, precision_fallback_reason=precision_fallback)
    # Report what the session ACTUALLY uses, not what we asked for.
    try:
        actual = [p[0] if isinstance(p, (tuple, list)) else p
                  for p in sess.get_providers()]
    except Exception:
        actual = list(providers)
    info = dict(info, session_providers=actual)
    if actual and actual[0] != info["provider"]:
        label = dict(_devices.ONNX_GPU_PROVIDERS).get(actual[0], "cpu")
        info.update(provider=actual[0], device=label,
                    is_gpu=actual[0] != _devices.CPU_PROVIDER)
        if actual[0] == _devices.CPU_PROVIDER and \
                info.get("fp16_applied"):
            info.update(
                precision="fp32", fp16_applied=False,
                precision_fallback_reason=(
                    "FP16 not applied: session actually runs on "
                    "CPUExecutionProvider (FP32 in AMVFX)"))
    key = (repo_id, filename, tuple(providers), fp16)
    _SESSION_CACHE[key] = (sess, dict(info), creation_fallback,
                           precision_fallback)
    return sess, info


def clear_session_cache():
    """Drop cached ONNX sessions (tests, and hosts that want memory back
    after a long run). Next backend construction rebuilds its session.
    Also forgets remembered GPU-init failures, so an explicit clear
    is the way to retry a provider after fixing a driver."""
    _SESSION_CACHE.clear()
    _PROVIDER_FAILURES.clear()


def _validate_model_output(out, pass_name: str) -> np.ndarray:
    """2-D float32 pass array from a raw ONNX output, or a loud error.

    A model returning NaN/inf (broken export, wrong provider, OOM
    garbage) used to flow through clip/resize and land as a silent
    black alpha/depth pass -- the job "succeeded" with a useless
    matte. A wrong-shaped output was just as silent: the old
    squeeze-loops took element [0] of whatever came back, so a
    (1, 3, H, W) tensor quietly became its first channel. Accept
    only the layouts these exports actually emit -- (H, W),
    (1, H, W), (1, 1, H, W) -- require finite values, and name the
    pass in every failure so the user knows which model broke.
    """
    a = np.asarray(out)
    if a.dtype == object or np.iscomplexobj(a) \
            or a.dtype == bool:
        raise RuntimeError(
            f"{pass_name} model returned non-numeric output "
            f"(dtype {a.dtype}, shape {a.shape}) -- refusing to "
            f"write a silent black {pass_name} pass; check the "
            "model download / device provider")
    if a.ndim == 2:
        d = a
    elif a.ndim == 3 and a.shape[0] == 1:
        d = a[0]
    elif a.ndim == 4 and a.shape[:2] == (1, 1):
        d = a[0, 0]
    else:
        raise RuntimeError(
            f"{pass_name} model returned unexpected shape "
            f"{a.shape} (expected (H, W), (1, H, W) or "
            f"(1, 1, H, W)) -- refusing to guess which slice is "
            f"the {pass_name} pass")
    if d.size == 0 or 0 in d.shape:
        raise RuntimeError(
            f"{pass_name} model returned an empty output "
            f"(shape {a.shape}) -- refusing to write a silent "
            f"black {pass_name} pass")
    d = np.asarray(d, dtype=np.float32)
    bad = int(np.count_nonzero(~np.isfinite(d)))
    if bad:
        raise RuntimeError(
            f"{pass_name} model returned {bad} non-finite "
            f"(NaN/inf) value(s) out of {d.size} -- refusing to "
            f"write a silent black {pass_name} pass; check the "
            "model download / device provider")
    return np.ascontiguousarray(d)


def _resize_interp(src_hw, dst_hw):
    """INTER_AREA only when actually shrinking; upscaling with
    INTER_AREA (decimation) produces blocky/aliased results, so
    enlargement uses INTER_LINEAR."""
    import cv2
    shrinking = dst_hw[0] * dst_hw[1] < src_hw[0] * src_hw[1]
    return cv2.INTER_AREA if shrinking else cv2.INTER_LINEAR


def _prep(sess, frame: np.ndarray, size_hw):
    """Resize + ImageNet-normalize a float RGB frame for an ONNX session."""
    import cv2
    h, w = size_hw
    img = cv2.resize(frame, (w, h),
                     interpolation=_resize_interp(frame.shape[:2],
                                                  (h, w)))
    img = (img - IMAGENET_MEAN) / IMAGENET_STD
    return np.ascontiguousarray(img.transpose(2, 0, 1)[None], dtype=np.float32)


def _prep_letterbox(frame: np.ndarray, size_hw):
    """Aspect-preserving prep: scale to fit, pad to the model size.

    Squashing a 16:9 frame into BiRefNet's square input distorts
    the subject the matte model sees (thin people, stretched
    edges). Letterbox instead: uniform scale, pad with the
    ImageNet mean colour (exactly 0 after normalisation, so the
    padding is neutral), and return the geometry so the output
    matte can be cropped back to the picture area.
    Returns (tensor, (top, left, scaled_h, scaled_w)).
    """
    import cv2
    th, tw = int(size_hw[0]), int(size_hw[1])
    h, w = frame.shape[:2]
    scale = min(th / h, tw / w)
    sh = max(1, int(round(h * scale)))
    sw = max(1, int(round(w * scale)))
    resized = cv2.resize(frame, (sw, sh),
                         interpolation=_resize_interp((h, w), (sh, sw)))
    canvas = np.empty((th, tw, 3), dtype=np.float32)
    canvas[:] = IMAGENET_MEAN
    top, left = (th - sh) // 2, (tw - sw) // 2
    canvas[top:top + sh, left:left + sw] = resized
    img = (canvas - IMAGENET_MEAN) / IMAGENET_STD
    tensor = np.ascontiguousarray(img.transpose(2, 0, 1)[None],
                                  dtype=np.float32)
    return tensor, (top, left, sh, sw)


def _crop_letterbox(out: np.ndarray, geometry, size_hw):
    """Crop a letterboxed model output back to the picture area.

    ``geometry`` is from _prep_letterbox; the output may be at a
    different resolution than the input tensor (dynamic exports),
    so the crop is mapped proportionally."""
    top, left, sh, sw = geometry
    th, tw = int(size_hw[0]), int(size_hw[1])
    oh, ow = out.shape[:2]
    y0 = int(round(top * oh / th))
    y1 = int(round((top + sh) * oh / th))
    x0 = int(round(left * ow / tw))
    x1 = int(round((left + sw) * ow / tw))
    y1, x1 = max(y1, y0 + 1), max(x1, x0 + 1)
    return out[y0:y1, x0:x1]


class DepthAnythingOnnx:
    """Relative depth (disparity-like: larger = nearer). Apache-2.0 weights."""

    repo = "onnx-community/depth-anything-v2-small"

    def __init__(self, device: str = "auto", size: int = 0,
                 local_files_only: bool = False,
                 provider_preference: str = "auto",
                 fp16: bool = False):
        self.sess, self.device_info = _onnx_session(
            self.repo, device=device,
            local_files_only=local_files_only,
            provider_preference=provider_preference, fp16=fp16)
        inp = self.sess.get_inputs()[0]
        shape = inp.shape  # [1,3,H,W], may contain dynamic dims
        native = (int(shape[2]) if isinstance(shape[2], int) else 518,
                  int(shape[3]) if isinstance(shape[3], int) else 518)
        # Speed/quality: a smaller square inference size when the
        # export accepts dynamic dims; fixed-shape exports keep
        # their native size (never feed a shape the graph rejects).
        if size and not isinstance(shape[2], int):
            self.size = (int(size), int(size))
        else:
            self.size = native
        self.in_name = inp.name

    def raw_depth(self, frame: np.ndarray) -> np.ndarray:
        import cv2
        x = _prep(self.sess, frame, self.size)
        out = self.sess.run(None, {self.in_name: x})[0]
        d = _validate_model_output(out, "depth")
        d = cv2.resize(d, (frame.shape[1], frame.shape[0]),
                       interpolation=cv2.INTER_LINEAR)
        return _validate_model_output(d, "depth")


class BiRefNetOnnx:
    """Foreground alpha matte in [0,1]. MIT weights (BiRefNet family)."""

    def __init__(self, quality: bool = False, device: str = "auto",
                 size: int = 0, local_files_only: bool = False,
                 provider_preference: str = "auto",
                 fp16: bool = False):
        self.quality = bool(quality)
        # Default is the 512x512 export: same MIT weights family, far lower
        # activation memory than the 1024px exports. quality=True uses the
        # full 1024px BiRefNet for machines with RAM/GPU headroom.
        self.repo = ("onnx-community/BiRefNet-ONNX" if quality
                     else "onnx-community/BiRefNet_512x512-ONNX")
        self.sess, self.device_info = _onnx_session(
            self.repo, device=device,
            local_files_only=local_files_only,
            provider_preference=provider_preference, fp16=fp16)
        inp = self.sess.get_inputs()[0]
        shape = inp.shape
        native = (int(shape[2]) if isinstance(shape[2], int) else 1024,
                  int(shape[3]) if isinstance(shape[3], int) else 1024)
        if size and not isinstance(shape[2], int):
            self.size = (int(size), int(size))
        else:
            self.size = native
        self.in_name = inp.name

    def alpha(self, frame: np.ndarray) -> np.ndarray:
        import cv2
        # Aspect-preserving letterbox (pad to the square model
        # input, crop the matte back) -- never squash the subject.
        x, geometry = _prep_letterbox(frame, self.size)
        out = self.sess.run(None, {self.in_name: x})[0]
        a = _validate_model_output(out, "alpha")
        # Logits vs probabilities: the BiRefNet ONNX exports used
        # here already emit probabilities in [0, 1] (sigmoid is in
        # the graph), so in-range output is used as-is. Only output
        # outside [0, 1] can be raw logits, and only then is a
        # sigmoid applied -- applying it unconditionally would
        # compress a real probability matte toward 0.5.
        if a.min() < 0.0 or a.max() > 1.0:
            a = 1.0 / (1.0 + np.exp(-a))
        a = _crop_letterbox(a, geometry, self.size)
        a = cv2.resize(a, (frame.shape[1], frame.shape[0]),
                       interpolation=cv2.INTER_LINEAR)
        return np.clip(_validate_model_output(a, "alpha"),
                       0.0, 1.0).astype(np.float32)


class MarigoldBackend:
    """GPU profile: intrinsic decomposition + model normals (diffusers).

    Weights: CreativeML Open RAIL++-M (see MODELS.md). Runs on CUDA when
    available; CPU works but is slow (minutes per frame at full size).
    """

    IID = "prs-eth/marigold-iid-appearance-v1-1"
    NORMALS = "prs-eth/marigold-normals-v1-1"

    def __init__(self, device: str = None, torch_preference="auto"):
        import torch
        from . import devices as _devices
        self.torch = torch
        if device in (None, "auto", "cpu", "gpu"):
            self.device, self.device_info = _devices.select_torch_device(
                device or "auto", torch_preference=torch_preference)
        else:  # explicit torch device string, e.g. "cuda:1"
            self.device = device
            self.device_info = {"requested": device, "device": device,
                                "is_gpu": not str(device).startswith("cpu"),
                                "fallback_reason": None}
        # "cuda:1" is CUDA too: an exact =="cuda" check silently
        # ran an explicit second GPU in float32 at CPU resolution.
        # fp16 on CUDA and MPS (v0.314.0: MPS ran fp32, doubling
        # Marigold memory on Apple silicon for no quality gain).
        self.dtype = (torch.float16 if self._is_cuda()
                      or str(self.device) == "mps"
                      else torch.float32)
        self.seed = MARIGOLD_SEED
        self._iid = None
        self._normals = None

    def _generator(self):
        """Fresh torch Generator seeded with the fixed seed, or None.

        A new generator per call (same seed every frame) makes a
        job reproducible and temporally stable instead of each
        frame rolling different diffusion noise. Guarded: no
        torch, an exotic device string, or a torch build without
        Generator support returns None and the pipeline runs
        unseeded rather than failing the job -- provenance still
        records the intended seed."""
        torch = getattr(self, "torch", None)
        if torch is None:
            return None
        try:
            gen = torch.Generator(device=str(self.device))
            gen.manual_seed(int(getattr(self, "seed", MARIGOLD_SEED)))
            return gen
        except Exception:
            try:
                gen = torch.Generator()
                gen.manual_seed(int(getattr(self, "seed",
                                            MARIGOLD_SEED)))
                return gen
            except Exception:
                return None

    def _call_pipe(self, pipe, img, steps, res):
        """Call a Marigold pipeline with the seeded generator when
        the installed diffusers pipeline accepts one."""
        kwargs = {"num_inference_steps": steps, "ensemble_size": 1,
                  "processing_resolution": res}
        gen = self._generator()
        if gen is not None:
            try:
                import inspect
                params = inspect.signature(pipe.__call__).parameters
                accepts = ("generator" in params or any(
                    p.kind == inspect.Parameter.VAR_KEYWORD
                    for p in params.values()))
            except (TypeError, ValueError):
                accepts = True
            if accepts:
                kwargs["generator"] = gen
        return pipe(img, **kwargs)

    def _is_cuda(self) -> bool:
        return str(self.device).startswith("cuda")

    def _processing_resolution(self) -> int:
        return 768 if self._is_cuda() \
            or str(self.device) == "mps" else 512

    def _memory_slicing(self, pipe):
        # Attention/VAE slicing trades a little speed for much
        # lower peak VRAM/RAM on large frames (v0.314.0).
        for name in ("enable_attention_slicing",
                     "enable_vae_slicing"):
            try:
                getattr(pipe, name)()
            except Exception:
                pass
            vae = getattr(pipe, "vae", None)
            try:
                getattr(vae, name.replace("vae_", ""))()
            except Exception:
                pass
        return pipe

    def _load_iid(self):
        if self._iid is None:
            import diffusers
            self._iid = self._memory_slicing(
                diffusers.MarigoldIntrinsicsPipeline.from_pretrained(
                    self.IID, torch_dtype=self.dtype).to(self.device))
        return self._iid

    def _load_normals(self):
        if self._normals is None:
            import diffusers
            self._normals = self._memory_slicing(
                diffusers.MarigoldNormalsPipeline.from_pretrained(
                    self.NORMALS, torch_dtype=self.dtype).to(
                        self.device))
        return self._normals

    def intrinsics(self, frame: np.ndarray, steps: int = 4):
        """Return dict with albedo (H,W,3), roughness (H,W), metallic (H,W)."""
        from PIL import Image
        pipe = self._load_iid()
        img = Image.fromarray((np.clip(frame, 0, 1) * 255).astype(np.uint8))
        res = self._processing_resolution()
        out = self._call_pipe(pipe, img, steps, res)
        vis = pipe.image_processor.visualize_intrinsics(
            out.prediction, pipe.target_properties)[0]
        res = {}
        for key in ("albedo", "roughness", "metallicity"):
            pil = vis[key]
            arr = np.asarray(pil).astype(np.float32) / 255.0
            if arr.ndim == 3:
                arr = arr[..., 0]
            res["metallic" if key == "metallicity" else key] = arr
        albedo = np.asarray(vis["albedo"]).astype(np.float32) / 255.0
        if albedo.shape[:2] != frame.shape[:2]:
            import cv2
            albedo = cv2.resize(albedo, (frame.shape[1], frame.shape[0]))
            for k in ("roughness", "metallic"):
                res[k] = cv2.resize(res[k], (frame.shape[1], frame.shape[0]))
        res["albedo"] = albedo
        return res

    def normals(self, frame: np.ndarray, steps: int = 4):
        """Return model normal map (H,W,3) float [0,1], OpenGL convention."""
        from PIL import Image
        pipe = self._load_normals()
        img = Image.fromarray((np.clip(frame, 0, 1) * 255).astype(np.uint8))
        res = self._processing_resolution()
        out = self._call_pipe(pipe, img, steps, res)
        vis = pipe.image_processor.visualize_normals(out.prediction)
        arr = np.asarray(vis[0]).astype(np.float32) / 255.0
        if arr.shape[:2] != frame.shape[:2]:
            import cv2
            arr = cv2.resize(arr, (frame.shape[1], frame.shape[0]))
        return arr.astype(np.float32)

    def _release_vram(self):
        """Actually hand GPU memory back after dropping a pipeline.

        Setting the attribute to None alone left the weights in
        torch's caching allocator (and in reference cycles until
        the next gc), so freeing IID before loading normals --
        the whole point of free_iid/free_normals on small-VRAM
        cards -- freed nothing the next pipeline could use.
        Guarded throughout: CPU-only torch, no CUDA, or a torch
        build without empty_cache must never make freeing fail.
        """
        import gc
        gc.collect()
        torch = getattr(self, "torch", None)
        try:
            cuda = getattr(torch, "cuda", None)
            if cuda is not None and cuda.is_available():
                cuda.empty_cache()
        except Exception:
            pass

    def free_iid(self):
        self._iid = None
        self._release_vram()

    def free_normals(self):
        self._normals = None
        self._release_vram()


class NormalCrafterBackend:
    """Video normals via NormalCrafter (ICCV 2025, Binyr/NormalCrafter).

    Temporally consistent video normal sequences from Stable Video
    Diffusion priors - the closest free analogue to the detailed,
    flicker-free normals Beeble advertises. Code: MIT. HF weights
    (Yanrui95/NormalCrafter) tagged Apache-2.0; note it is fine-tuned
    from Stable Video Diffusion, so commercial users should also check
    Stability AI's terms.

    GPU-only in practice (~6 GB VRAM at 512px, ~20 GB at 1024x576).
    This backend shells out to a local clone of the upstream repo:
    set NORMALCRAFTER_HOME or clone into third_party/NormalCrafter.
    It cannot run on a CPU-only box (including this dev VM), so it is
    wired and documented but verified only on GPU machines / Spaces.
    """

    def __init__(self, home: str = None):
        import os
        home = home or os.environ.get("NORMALCRAFTER_HOME") or os.path.join(
            os.path.dirname(os.path.dirname(os.path.abspath(__file__))),
            "third_party", "NormalCrafter")
        self.home = home
        self.run_py = os.path.join(home, "run.py")

    def availability_reason(self):
        """None when usable, else the exact missing piece + fix.

        Preflight/run check this BEFORE generate: discovering a
        missing clone or GPU only after the full model generate
        (the old flow) burned minutes to fail at the last stage."""
        import os
        if not os.path.isfile(self.run_py):
            return (f"NormalCrafter clone not found at {self.home!r} "
                    "(no run.py) — clone "
                    "https://github.com/Binyr/NormalCrafter and set "
                    "NORMALCRAFTER_HOME to it, or use "
                    "normal_backend='auto'")
        try:
            import torch
            cuda = torch.cuda.is_available()
        except Exception:
            cuda = False
        if not cuda:
            return ("NormalCrafter needs a CUDA GPU (~6 GB VRAM at "
                    "512px, ~20 GB at 1024x576) and none is "
                    "available to torch — run on a CUDA machine or "
                    "use normal_backend='auto'")
        return None

    def is_available(self) -> bool:
        return self.availability_reason() is None

    def normals_for_video(self, video_path: str, work_dir: str,
                          max_res: int = 512):
        """Run upstream inference; return sorted list of normal PNG paths.

        Output goes to a FRESH unique subfolder of work_dir: a
        reused folder's stale PNGs from an earlier run used to be
        counted as this run's frames. Callers pass a staging/temp
        work_dir, never the live job folder."""
        import os
        import subprocess
        import sys
        import tempfile
        reason = self.availability_reason()
        if reason:
            raise RuntimeError(reason)
        os.makedirs(work_dir, exist_ok=True)
        out_dir = tempfile.mkdtemp(prefix="normalcrafter_out_",
                                   dir=work_dir)
        cmd = [sys.executable, self.run_py, "--video-path", video_path,
               "--save-path", out_dir, "--max-res", str(max_res)]
        r = subprocess.run(cmd, cwd=self.home, capture_output=True, text=True)
        if r.returncode != 0:
            raise RuntimeError(f"NormalCrafter failed: {r.stderr[-800:]}")
        pngs = []
        for root, _dirs, files in os.walk(out_dir):
            for fn in sorted(files):
                if fn.lower().endswith(".png"):
                    pngs.append(os.path.join(root, fn))
        return sorted(pngs)


class MoGeBackend:
    """Optional geometry backend: metric depth + normals from MoGe-2.

    Code is MIT but the weights are CC-BY-NC-SA-4.0 (non-commercial
    only) per microsoft/MoGe - do not wire this into a commercial
    default path.

    Requires `pip install git+https://github.com/microsoft/MoGe.git`.
    """

    def __init__(self, model_id: str = "Ruicheng/moge-2-vitl-normal", torch_preference="auto"):
        import torch
        from moge.model.v2 import MoGeModel
        self.torch = torch
        from . import devices as _devices
        self.device, self.device_info = _devices.select_torch_device("auto", torch_preference=torch_preference)
        self.model = MoGeModel.from_pretrained(model_id).to(self.device).eval()

    def geometry(self, frame: np.ndarray):
        """Return (metric_depth (H,W) float, normal (H,W,3) float [0,1])."""
        torch = self.torch
        x = torch.tensor(frame.transpose(2, 0, 1), dtype=torch.float32,
                         device=self.device)
        with torch.no_grad():
            out = self.model.infer(x, use_fp16=False)  # CPU: fp16 conv mismatches float biases
        depth = out["depth"].detach().cpu().numpy().astype(np.float32)
        depth = np.where(np.isfinite(depth), depth, 0.0)
        normal = out["normal"].detach().cpu().numpy().astype(np.float32)
        # MoGe normals are OpenCV camera-space unit vectors (y down,
        # z into the screen); convert to the OpenGL image convention
        # (y up, z out of the screen toward the viewer).
        normal[..., 1] *= -1.0
        normal[..., 2] *= -1.0
        normal = normal * 0.5 + 0.5
        return depth, np.clip(normal, 0, 1).astype(np.float32)
