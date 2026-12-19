"""Pure-numpy geometry / PBR derivations for AMVFX.

These are deterministic, physically-grounded derivations used to complete
the Beeble-style pass set from the AI-estimated passes:

- normal from depth      (screen-space gradient of the depth field)
- AO from depth          (local depth-occlusion approximation, SSAO-lite)
- specular F0            (standard PBR dielectric F0 = 0.04 blended to the
                          base colour by metallic: F0 = mix(0.04, albedo, metallic))
"""
import math

import numpy as np

def _finite_array(arr, name, ndim=None, channels=None):
    """Coerce to float32, rejecting wrong shape / non-finite pixels.

    Model outputs with NaN/inf used to flow straight into normals/AO
    and poison whole passes silently; fail loudly at the boundary.
    """
    try:
        a = np.asarray(arr, dtype=np.float32)
    except (TypeError, ValueError) as exc:
        raise ValueError(f"{name} must be a numeric array") from exc
    if ndim is not None and a.ndim != ndim:
        raise ValueError(f"{name} must be {ndim}D, got shape {a.shape}")
    if channels is not None and (a.ndim != 3 or a.shape[2] != channels):
        raise ValueError(
            f"{name} must be (H, W, {channels}), got shape {a.shape}")
    if a.size == 0:
        raise ValueError(f"{name} must not be empty")
    if not np.all(np.isfinite(a)):
        raise ValueError(f"{name} contains NaN/inf pixels")
    return a


def _finite_scalar(value, name, lo=None, hi=None):
    if isinstance(value, bool) or not isinstance(value, (int, float)) \
            or not math.isfinite(value):
        raise ValueError(f"{name} must be a finite number, got {value!r}")
    if lo is not None and value < lo:
        raise ValueError(f"{name} must be >= {lo}, got {value}")
    if hi is not None and value > hi:
        raise ValueError(f"{name} must be <= {hi}, got {value}")
    return float(value)


def depth_to_normal(depth: np.ndarray, strength: float = 1.0) -> np.ndarray:
    """Convert a [0,1] depth map (H,W) float to an OpenGL-style normal map.

    Returns float array (H,W,3) in [0,1], where the stored vector is
    n*0.5+0.5 and +Y is up (OpenGL convention, matching Beeble's spec).
    """
    d = _finite_array(depth, "depth", ndim=2)
    strength = _finite_scalar(strength, "strength", lo=0.0)
    gy, gx = np.gradient(d)  # one-sided at borders, central inside
    nx = -gx * strength
    ny = gy * strength  # image Y is down; OpenGL normal green is up
    nz = np.ones_like(d)
    norm = np.sqrt(nx * nx + ny * ny + nz * nz) + 1e-8
    n = np.stack([nx / norm, ny / norm, nz / norm], axis=-1)
    return (n * 0.5 + 0.5).astype(np.float32)


def ao_from_depth(depth: np.ndarray, radius: int = 9, power: float = 1.0) -> np.ndarray:
    """Approximate ambient occlusion from a [0,1] depth map.

    A pixel that sits in a local depth 'valley' (closer surroundings on
    average after blur, i.e. recessed areas) is darkened. This is an
    approximation for preview/comp use, not a ray-traced AO.
    Returns (H,W) float in [0,1] where 1 = unoccluded.
    """
    d = _finite_array(depth, "depth", ndim=2)
    if isinstance(radius, bool) or not isinstance(radius, int) \
            or radius < 1:
        raise ValueError(f"radius must be an integer >= 1, got {radius!r}")
    power = _finite_scalar(power, "power", lo=0.0, hi=1.0)
    k = max(3, radius if radius % 2 == 1 else radius + 1)
    # box blur via cumulative sums (fast, no scipy dependency)
    padded = np.pad(d, ((k // 2, k // 2), (k // 2, k // 2)), mode="edge")
    cs = padded.cumsum(axis=0).cumsum(axis=1)
    cs = np.pad(cs, ((1, 0), (1, 0)), mode="constant")
    h, w = d.shape
    total = (cs[k:k + h, k:k + w] - cs[0:h, k:k + w] - cs[k:k + h, 0:w] + cs[0:h, 0:w])
    local_mean = total / float(k * k)
    # depth here is disparity-like (1 = near). Recessed = local mean nearer than pixel.
    occ = np.clip((local_mean - d) * 4.0, 0.0, 1.0)
    ao = np.clip(1.0 - occ * power, 0.0, 1.0)
    return ao.astype(np.float32)


def srgb_to_linear(a):
    """sRGB-encoded [0,1] -> linear-light [0,1] (exact sRGB EOTF)."""
    a = np.clip(np.asarray(a, np.float32), 0.0, 1.0)
    return np.where(a <= 0.04045, a / 12.92,
                    ((a + 0.055) / 1.055) ** 2.4).astype(np.float32)


def linear_to_srgb(a):
    """Linear-light [0,1] -> sRGB-encoded [0,1] (exact inverse)."""
    a = np.clip(np.asarray(a, np.float32), 0.0, None)
    return np.where(a <= 0.0031308, a * 12.92,
                    1.055 * a ** (1.0 / 2.4) - 0.055).astype(np.float32)


def specular_f0(basecolor: np.ndarray, metallic: np.ndarray) -> np.ndarray:
    """Specular reflectance at normal incidence (F0), per PBR convention.

    basecolor: (H,W,3) float [0,1] albedo in the SAME space the
    result is used in -- F0 is a linear physical quantity, so pass
    linear albedo for a linear F0 (mixing in sRGB space then
    linearizing crushes the dielectric 0.04 to 0.003, ~13x too
    weak; that inconsistency made a job render differently with
    vs without its specular pass).
    metallic:  (H,W) float [0,1]
    Returns (H,W,3) float [0,1]: 0.04 grey for dielectrics, tinted by the
    base colour for metals.
    """
    base = _finite_array(basecolor, "basecolor", channels=3)
    metal = _finite_array(metallic, "metallic", ndim=2)
    if metal.shape != base.shape[:2]:
        raise ValueError(
            f"metallic shape {metal.shape} does not match basecolor "
            f"{base.shape[:2]}")
    m = np.clip(metal, 0.0, 1.0)[..., None]
    dielectric = np.full_like(base, 0.04, dtype=np.float32)
    return (dielectric * (1.0 - m)
            + np.clip(base, 0.0, 1.0) * m).astype(np.float32)


def convert_normal_format(normal: np.ndarray, fmt: str = "opengl") -> np.ndarray:
    """Convert a stored [0,1] normal map between tangent conventions.

    AMVFX generates OpenGL convention (green = +Y up), matching Beeble's
    export spec. Unreal and some tools expect DirectX (green = -Y down):
    that conversion is exactly a flip of the green channel's direction.
    """
    n = _finite_array(normal, "normal", channels=3)
    if isinstance(fmt, str):
        fmt = fmt.strip().lower()
    if fmt == "opengl":
        return n.copy()
    if fmt == "directx":
        out = n.copy()
        out[..., 1] = 1.0 - out[..., 1]
        return out
    raise ValueError(f"unknown normal format: {fmt}")


# About normal *spaces*: estimators (Depth Anything, MoGe, Marigold,
# NormalCrafter) all output camera-space normals. Beeble's spec labels its
# normals "object space". For a 2.5D plate the plate itself is the object:
# with the plate unrotated at the origin, plate/object space and camera
# space coincide up to the axis convention, which is why AMVFX declares
# the plate frame in the manifest ("normal_space": "object (plate frame)")
# when the object export is chosen. True per-object space for *segmented
# scene objects* would require each object's pose, which a monocular
# plate does not contain; AMVFX does not fake it.


def normalize_depth(raw: np.ndarray, lo: float, hi: float) -> np.ndarray:
    """Normalize a raw depth/disparity field to [0,1] with fixed lo/hi so a
    whole clip shares one scale (temporal stability)."""
    lo = _finite_scalar(lo, "lo")
    hi = _finite_scalar(hi, "hi")
    field = _finite_array(raw, "raw depth", ndim=2)
    if hi - lo < 1e-8:
        return np.zeros_like(field, dtype=np.float32)
    return np.clip((field - lo) / (hi - lo), 0.0, 1.0).astype(np.float32)


def percentile_range(frames_raw, lo_pct: float = 2.0, hi_pct: float = 98.0):
    """Global percentile range across a list of raw depth frames."""
    lo_pct = _finite_scalar(lo_pct, "lo_pct", lo=0.0, hi=100.0)
    hi_pct = _finite_scalar(hi_pct, "hi_pct", lo=0.0, hi=100.0)
    if hi_pct < lo_pct:
        raise ValueError("hi_pct must be >= lo_pct")
    frames = [_finite_array(f, "depth frame", ndim=2)
              for f in frames_raw]
    if not frames:
        raise ValueError("percentile_range needs at least one frame")
    allv = np.concatenate([f.ravel()[::17] for f in frames])
    lo, hi = np.percentile(allv, [lo_pct, hi_pct])
    return float(lo), float(hi)
