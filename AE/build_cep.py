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
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
SRC = HERE / "cep-extension"
OUT = HERE / "AMVFX_CEP_Source.zip"
REQUIRED = ("CSXS/manifest.xml", "client/index.html", "client/main.js",
            "client/styles.css", "client/CSInterface.js",
            "host/AMVFX_Host.jsx")


def build(out=OUT):
    files = sorted(p for p in SRC.rglob("*") if p.is_file())
    names = [p.relative_to(SRC).as_posix() for p in files]
    missing = [r for r in REQUIRED if r not in names]
    assert not missing, f"CEP package missing: {missing}"
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for p in files:
            z.write(p, p.relative_to(SRC))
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
