"""Package the AMVFX CEP extension (Window > Extensions > AMVFX).

Builds AE/AMVFX_CEP_Source.zip from AE/cep-extension/ with the CEP
layout at the zip root (CSXS/manifest.xml, client/, host/) — the
structure a .zxp contains. Zips are gitignored / cannot ride the
text-only snapshot push, so this script is the tracked source of
truth; run it after any panel change:

    python3 AE/build_cep.py

Signed .zxp: Adobe's ZXPSignCmd is Windows/macOS-only, so signing
cannot happen on the Linux build VM. On Windows/Mac:

    ZXPSignCmd -sign AE/cep-extension AMVFX.zxp cert.p12 <password> -tsa http://timestamp.digicert.com

(self-signed cert via: ZXPSignCmd -selfSignedCert US CA AMVFX AMVFX
<password> cert.p12). Until signed, install unsigned: copy
cep-extension/ to the CEP extensions folder as com.amvfx.panel and
set PlayerDebugMode=1 — the AMVFX installer does both (AE/README.md).
"""
import os
import re
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "cep-extension"
OUT = HERE / "AMVFX_CEP_Source.zip"
REQUIRED = ("CSXS/manifest.xml", "client/index.html", "client/main.js",
            "client/styles.css", "client/CSInterface.js",
            "host/AMVFX_Host.jsx",
            # The manifest's <Icons> point at these; a zip built
            # before make_icons ran shipped without them and AE
            # showed a generic panel icon with no build error.
            "images/IconLight.png", "images/IconLight@2X.png",
            "images/IconLightRollOver.png",
            "images/IconLightRollOver@2X.png",
            "images/IconDark.png", "images/IconDark@2X.png",
            "images/IconDarkRollOver.png",
            "images/IconDarkRollOver@2X.png")
# Never package: interrupted atomic icon writes leave *.tmp beside
# the icons, and editor/OS junk must not ride into the extension.
_JUNK_SUFFIXES = (".tmp", ".pyc", ".zip")
_JUNK_NAMES = {".DS_Store", "Thumbs.db"}


def _assert_version_coherence():
    """Release gate: AMVFX_CEP_Source.zip sat at v0.288 while
    the panel moved on. Fail the build when the CEP manifest
    version disagrees with ../VERSION (when present)."""
    version_file = HERE.parent / "VERSION"
    if not version_file.is_file():
        return
    version = version_file.read_text(encoding="utf-8").strip()
    manifest = (SRC / "CSXS" / "manifest.xml").read_text(
        encoding="utf-8")
    match = re.search(r'ExtensionBundleVersion="([^"]+)"',
                      manifest)
    assert match and match.group(1) == version, (
        f"CEP manifest ExtensionBundleVersion "
        f"{match.group(1) if match else '(none)'} != VERSION "
        f"{version} — bump both before building the zip")


def _files():
    return sorted(
        p for p in SRC.rglob("*")
        if p.is_file() and "__pycache__" not in p.parts
        and p.name not in _JUNK_NAMES
        and not p.name.endswith(_JUNK_SUFFIXES))


def build(out=OUT):
    _assert_version_coherence()
    files = _files()
    names = [p.relative_to(SRC).as_posix() for p in files]
    missing = [r for r in REQUIRED if r not in names]
    assert not missing, (
        f"CEP package missing: {missing} "
        "(panel icons are generated: python3 desktop/make_icons.py)")
    # Atomic: an interrupted build must not leave a half-written
    # zip that looks installable.
    tmp = Path(str(out) + ".tmp")
    with zipfile.ZipFile(tmp, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(SRC))
    os.replace(tmp, out)
    return out, names


def main():
    out, names = build()
    print(f"{out.name}: {len(names)} file(s)")
    for n in names:
        print(" ", n)
    print("Unsigned install: see AE/README.md (PlayerDebugMode). "
          "Signed .zxp needs ZXPSignCmd on Windows/macOS.")


if __name__ == "__main__":
    main()
