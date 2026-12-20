"""Windows-safe, length-bounded output naming (v0.124.0).

Audit findings this fixes: the default job folder was the raw source
stem + "_amvfx" with no sanitisation, so a 250-char stem produced a
256-char folder component (past the 255 limit -- creation failed only
after the whole generate, since the folder is made at export time), a
200-char accented stem was 406 UTF-8 bytes, stems carrying characters
Windows forbids (<>:"/\\|?* and control chars, e.g. from a Linux/macOS
share) made an uncreatable folder on Windows, and whitespace/dot-only
stems produced leading-space or hidden folders. Explicit output paths
were not checked at all: preflight said OK for a folder literally
named CON (a Windows device), "job. " (Win32 silently strips the
trailing dot/space, so the folder on disk differs from the manifest),
a 260-char component, an empty path, and even the filesystem root.
The version collision policy appended "_2" without a length check,
pushing a 254-char folder to 256.

Rules (Microsoft's documented Windows naming rules, applied on every
OS so a job made on one machine opens on another): no <>:"/\\|?* or
control characters in a component, no trailing dot/space, reserved
device names (CON/PRN/AUX/NUL/COM0-9/LPT0-9/CONIN$/CONOUT$, with or
without an extension) are not usable names, and a component is at
most 255 UTF-16 code units (NTFS) and 255 UTF-8 bytes (ext4/APFS).

Derived names are sanitised deterministically; whenever sanitisation
or truncation changes a name, a short FNV-1a hash of the original is
inserted, so two different clips that would clean/truncate to the
same folder (``a:b.mp4`` vs ``a?b.mp4``, two 250-char stems sharing a
prefix) never silently merge into one job. Names that are already
safe are returned byte-for-byte unchanged, so existing job folders
keep their names and resume keeps hitting. Explicit user paths are
validated, never rewritten: a path the user typed either works as
typed or fails up front naming the problem. (``..``/absolute explicit
paths stay legal -- choosing where a job goes is the user's call;
only derived names are confined to the source's folder.)
"""
import os
import re
import unicodedata

MAX_COMPONENT_UNITS = 255   # NTFS: UTF-16 code units per component
MAX_COMPONENT_BYTES = 255   # ext4/APFS: UTF-8 bytes per component
# Derived job folders cap lower: leaves room for the version policy's
# "_2".."_999" suffix and for "<folder>/basecolor/frame_0000.png"
# under legacy Windows MAX_PATH (260) for typical parent paths.
JOB_FOLDER_MAX = 200

_ILLEGAL = set('<>:"/\\|?*')
_RESERVED = ({"CON", "PRN", "AUX", "NUL", "CONIN$", "CONOUT$"}
             | {f"COM{i}" for i in range(10)}
             | {f"LPT{i}" for i in range(10)})
_DRIVE_RE = re.compile(r"^[A-Za-z]:$")


def _hash8(text):
    """FNV-1a 32-bit of the UTF-8 bytes, 8 hex chars. Mirrored in the
    AE panels' JS so every surface derives the same folder name."""
    h = 0x811C9DC5
    for b in text.encode("utf-8", "surrogatepass"):
        h ^= b
        h = (h * 0x01000193) & 0xFFFFFFFF
    return f"{h:08x}"


def _units(text):
    return len(text.encode("utf-16-le", "surrogatepass")) // 2


def _bytes(text):
    return len(text.encode("utf-8", "surrogatepass"))


def _fits(text, max_units, max_bytes):
    return _units(text) <= max_units and _bytes(text) <= max_bytes


def _truncate(text, max_units, max_bytes):
    out = []
    units = nbytes = 0
    for ch in text:
        u = 2 if ord(ch) > 0xFFFF else 1
        b = len(ch.encode("utf-8", "surrogatepass"))
        if units + u > max_units or nbytes + b > max_bytes:
            break
        out.append(ch)
        units += u
        nbytes += b
    return "".join(out).rstrip(" .")


def _is_reserved(component):
    stem = component.split(".", 1)[0].rstrip(" .").upper()
    return stem in _RESERVED


def safe_component(raw, keep_suffix="", fallback="clip",
                   max_units=JOB_FOLDER_MAX, max_bytes=JOB_FOLDER_MAX):
    """One path component made Windows-safe and length-bounded.

    ``keep_suffix`` (e.g. "_amvfx", "_look.png") is preserved at the
    end; truncation and the disambiguating hash go before it. A name
    that is already safe and within bounds is returned unchanged.
    """
    original = unicodedata.normalize("NFC", str(raw))
    name = original
    if keep_suffix and name.endswith(keep_suffix):
        core = name[:-len(keep_suffix)]
    else:
        core, keep_suffix = name, ""
    core = "".join("_" if (ch in _ILLEGAL or ord(ch) < 32
                           or ord(ch) == 127) else ch
                   for ch in core)
    # Leading spaces/dots: hidden folder on Unix, stripped/odd in
    # Windows dialogs. Trailing dots/spaces are stripped by Win32.
    core = core.lstrip(" .").rstrip(" .")
    if not core:
        core = fallback
    candidate = core + keep_suffix
    if _is_reserved(candidate):
        # CON -> CON_, con.txt -> con_.txt (reserved with any ext).
        if "." in candidate:
            head, rest = candidate.split(".", 1)
            candidate = head.rstrip(" .") + "_." + rest
        else:
            candidate = candidate + "_"
        core = candidate[:-len(keep_suffix)] if keep_suffix else candidate
    if candidate == original and _fits(candidate, max_units, max_bytes):
        return candidate
    # Changed or too long: hash of the ORIGINAL name keeps distinct
    # sources distinct after cleaning/truncation. The tag goes before
    # the kept suffix, or before a file extension, never after it.
    tag = "-" + _hash8(original)
    tail = keep_suffix
    if not tail and "." in core[1:]:
        core, ext = core.rsplit(".", 1)
        tail = "." + ext
    budget_units = max_units - _units(tail) - len(tag)
    budget_bytes = max_bytes - _bytes(tail) - len(tag)
    core = _truncate(core, budget_units, budget_bytes) or fallback
    return core + tag + tail


def _split_path(path):
    """(parent, basename) splitting on both separators, so a Windows
    path handed to a Linux/macOS run (AE panels, shared settings)
    still derives the folder beside the source, not in the cwd."""
    text = str(path).rstrip("/\\")
    idx = max(text.rfind("/"), text.rfind("\\"))
    if idx < 0:
        return "", text
    return text[:idx], text[idx + 1:]


def folder_name(path):
    """Final component of a path (either separator style)."""
    return _split_path(path)[1]


def _stem(basename):
    if "." in basename[1:]:
        return basename.rsplit(".", 1)[0]
    return basename


def default_job_name(input_path):
    """Safe "<stem>_amvfx" folder name for a source file."""
    _parent, base = _split_path(input_path)
    stem = _stem(base)
    return safe_component(stem + "_amvfx", keep_suffix="_amvfx")


def default_job_dir(input_path):
    """Job folder beside the source: <source dir>/<stem>_amvfx."""
    parent, _base = _split_path(input_path)
    name = default_job_name(input_path)
    if not parent:
        return name
    sep = "\\" if ("\\" in str(input_path)
                   and "/" not in str(input_path)) else "/"
    return parent + sep + name


def settings_suffix(effective):
    """Opt-in settings suffix for a job folder, e.g.
    ``_amvfx_balanced_a512_d384``: speed profile + the EFFECTIVE
    alpha/depth sizes that will run (after overrides), so two
    dialled-in variants of one clip sit in visibly different
    folders. ``effective`` is a speed.resolve/effective_settings
    dict. Components are validated, never trusted raw: a profile
    name with path characters must not escape the folder name."""
    eff = effective or {}
    profile = str(eff.get("speed_profile") or "balanced").lower()
    if not re.fullmatch(r"[a-z0-9][a-z0-9_-]*", profile):
        raise ValueError(
            f"speed_profile {profile!r} cannot go in a folder name")
    try:
        alpha = int(eff["alpha_size"])
        depth = int(eff["depth_size"])
    except (KeyError, TypeError, ValueError):
        raise ValueError(
            "settings suffix needs effective alpha_size/depth_size, "
            f"got {effective!r}") from None
    if alpha <= 0 or depth <= 0:
        raise ValueError(
            "settings suffix sizes must be positive, got "
            f"alpha {alpha} depth {depth}")
    return f"_amvfx_{profile}_a{alpha}_d{depth}"


def apply_settings_suffix(out_dir, suffix):
    """``out_dir`` with the settings suffix on its final component.

    A plain derived ``<stem>_amvfx`` becomes
    ``<stem>_amvfx_balanced_a512_d384`` (the suffix replaces the
    bare ``_amvfx`` marker, it does not stack after it); a custom
    folder gets the suffix appended. Idempotent: a folder already
    carrying this exact suffix -- including a version-policy
    ``_2`` sibling of a suffixed folder, which desktop resolves
    before pipeline.run sees it -- is returned unchanged, so the
    suffix can never double. The result goes through
    safe_component with the suffix kept, so a long/illegal stem is
    truncated/hashed before the suffix, never past the limit."""
    if not suffix:
        return out_dir
    parent, base = _split_path(out_dir)
    if base.endswith(suffix) or re.search(
            re.escape(suffix) + r"_\d+$", base):
        return out_dir
    core = base[:-len("_amvfx")] if base.endswith("_amvfx") else base
    name = safe_component(core + suffix, keep_suffix=suffix)
    if not parent:
        return name
    sep = "\\" if ("\\" in str(out_dir)
                   and "/" not in str(out_dir)) else "/"
    return parent + sep + name


def default_look_path(image_path):
    """Safe "<stem>_look.png" beside the image (Stage & Looks)."""
    parent, base = _split_path(image_path)
    name = safe_component(_stem(base) + "_look.png",
                          keep_suffix="_look.png")
    if not parent:
        return name
    sep = "\\" if ("\\" in str(image_path)
                   and "/" not in str(image_path)) else "/"
    return parent + sep + name


def versioned_sibling(out_dir, n):
    """out_dir with a "_<n>" version suffix, length-fitted: a folder
    already at the component limit is truncated with a hash instead
    of the suffix pushing it past 255."""
    parent, base = _split_path(out_dir)
    suffix = f"_{n}"
    if _fits(base + suffix, MAX_COMPONENT_UNITS, MAX_COMPONENT_BYTES):
        name = base + suffix
    else:
        name = safe_component(base + suffix, keep_suffix=suffix,
                              max_units=MAX_COMPONENT_UNITS,
                              max_bytes=MAX_COMPONENT_BYTES)
    if not parent:
        return name
    sep = "\\" if ("\\" in str(out_dir)
                   and "/" not in str(out_dir)) else "/"
    return parent + sep + name


def _component_problems(component):
    problems = []
    bad = sorted({ch for ch in component
                  if ch in _ILLEGAL or ord(ch) < 32 or ord(ch) == 127})
    if bad:
        problems.append(
            f"contains character(s) Windows forbids in names "
            f"({''.join(bad)!r} of <>:\"/\\|?* and control chars)")
    if component != component.rstrip(" ."):
        problems.append(
            "ends with a dot/space, which Windows silently strips "
            "(the folder on disk would differ from the manifest)")
    if _is_reserved(component):
        problems.append(
            "is a reserved Windows device name (CON/PRN/AUX/NUL/"
            "COM0-9/LPT0-9), unusable as a folder name there")
    if not _fits(component, MAX_COMPONENT_UNITS, MAX_COMPONENT_BYTES):
        problems.append(
            f"is {_units(component)} UTF-16 units / "
            f"{_bytes(component)} UTF-8 bytes, past the 255 "
            "per-component limit")
    return problems


def validate_output_path(out_dir):
    """(errors, warnings) for an explicit output folder path.

    Errors block before any decode/model work; each names the fix.
    Only the final component (and not-yet-existing intermediates,
    which generate would create) are hard errors -- an existing
    parent folder with an exotic-but-real name on this OS is a
    warning, since the job can still be written there.
    """
    errors, warnings = [], []
    text = "" if out_dir is None else str(out_dir)
    if not text.strip():
        return (["output folder is empty — choose a folder for the "
                 "job (e.g. the '<clip>_amvfx' folder beside the "
                 "source)"], warnings)
    # NOT text.strip(): a trailing dot/space on the final component
    # is exactly what must be detected, not stripped away first.
    stripped = text
    if text.strip() in ("/", "\\") or re.fullmatch(
            r"[A-Za-z]:[\\/]*", text.strip()):
        return ([f"output folder {text!r} is a filesystem root — "
                 "choose a job folder inside it instead"], warnings)
    parts = [p for p in re.split(r"[/\\]+", stripped)
             if p not in ("", ".", "..") and not _DRIVE_RE.match(p)]
    if not parts:
        return ([f"output folder {text!r} names no folder — choose "
                 "a job folder path"], warnings)
    # Existence of intermediate prefixes (native paths only; a
    # foreign-separator path simply reports every component).
    for i, part in enumerate(parts):
        problems = _component_problems(part)
        if not problems:
            continue
        is_final = i == len(parts) - 1
        if "\\" in stripped and os.sep != "\\":
            exists = False
        else:
            prefix = os.path.join(*parts[:i + 1])
            if stripped.startswith(("/", "\\")):
                prefix = os.sep + prefix
            exists = os.path.isdir(prefix)
        for problem in problems:
            msg = (f"output folder component {part!r} {problem} — "
                   "rename that part of the output path")
            if is_final or not exists:
                errors.append(msg)
            else:
                warnings.append(msg + " (existing folder; the job "
                                      "will still be written there)")
    if len(stripped) > 240:
        warnings.append(
            f"output path is {len(stripped)} characters; frame "
            "paths inside it (e.g. basecolor/frame_0000.png) may "
            "pass legacy Windows MAX_PATH (260) in tools without "
            "long-path support — a shorter parent path is safer")
    return errors, warnings
