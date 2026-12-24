#!/usr/bin/env python3
"""Generate AMVFX icon binaries from the design in assets/icon.svg.

The SVG is the source of truth in git; PNG/ICO are generated (they
cannot ride the text-only snapshot push), so the installer, launcher
and Electron build call this to (re)create:

  desktop/assets/icon.png      1024px app icon
  desktop/assets/icon-512.png / icon-256.png / icon-128.png
  desktop/assets/icon.ico      Windows multi-size (shortcut + exe)
  desktop/renderer/favicon.ico browser/Electron favicon
  desktop/renderer/favicon.png 64px
  desktop/assets/icon-mac.png  1024px macOS icon (artwork inset to
      the ~824px body macOS expects; a full-bleed icon renders
      oversized beside native Dock icons)
  AE/cep-extension/images/Icon{Light,Dark}{,RollOver}.png (+ @2X)
      After Effects CEP panel-tab icons (23px + 46px hi-DPI, per
      Adobe's CEP cookbook); the manifest's <Icons> entries point
      here, so without generation AE shows a generic panel icon.
      Light/Dark are distinct theme-appropriate marks on a
      transparent ground (they used to be byte-identical dark
      squares) and RollOver is its own brighter ringed variant,
      so hovering the panel tab gives visible feedback.

Pure Pillow drawing, no font dependency: gradient rounded square,
speedlines, crescent moon, gel-gradient "A" with a play-triangle
counter, gold sparkle. Sizes <= 48px use the simplified small mark
(assets/icon-small.svg: one bold flat A, no fine detail) so the
favicon/taskbar icon stays legible at 16px instead of turning to
mush; larger sizes keep the full artwork.
"""
import os

HERE = os.path.dirname(os.path.abspath(__file__))
ASSETS = os.path.join(HERE, "assets")
RENDERER = os.path.join(HERE, "renderer")
S = 1024  # master canvas

# CEP panel icons: (filename, pixel size). Adobe's cookbook: the
# manifest names IconLight/IconDark and the host picks the @2X file
# on hi-DPI displays. 23px is the panel-tab size.
CEP_ICONS = (("IconLight.png", 23), ("IconLight@2X.png", 46),
             ("IconLightRollOver.png", 23),
             ("IconLightRollOver@2X.png", 46),
             ("IconDark.png", 23), ("IconDark@2X.png", 46),
             ("IconDarkRollOver.png", 23),
             ("IconDarkRollOver@2X.png", 46))
# filename -> (theme, rollover): Normal/RollOver serve the light AE
# UI, DarkNormal/DarkRollOver the dark UI (CEP cookbook <Icons>).
CEP_VARIANTS = {
    "IconLight.png": ("light", False),
    "IconLight@2X.png": ("light", False),
    "IconLightRollOver.png": ("light", True),
    "IconLightRollOver@2X.png": ("light", True),
    "IconDark.png": ("dark", False),
    "IconDark@2X.png": ("dark", False),
    "IconDarkRollOver.png": ("dark", True),
    "IconDarkRollOver@2X.png": ("dark", True),
}


def cep_images_dir():
    """AE/cep-extension/images next to this desktop/ folder.

    Derived from ASSETS (not HERE) so tests that redirect ASSETS to
    a tmp tree get an isolated CEP folder too: real layout is
    <root>/desktop/assets, a redirected one is <tmp>/assets.
    """
    desktop_dir = os.path.dirname(os.path.abspath(ASSETS))
    if os.path.basename(desktop_dir) == "desktop":
        root = os.path.dirname(desktop_dir)
    else:
        root = desktop_dir
    return os.path.join(root, "AE", "cep-extension", "images")


def _lerp(a, b, t):
    return tuple(int(a[i] + (b[i] - a[i]) * t) for i in range(3))


def draw_icon(size=S):
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    # diagonal gradient background, masked to rounded square
    grad = Image.new("RGB", (S, S))
    px = grad.load()
    stops = [(0.0, (43, 16, 85)), (0.55, (123, 47, 247)),
             (1.0, (11, 42, 74))]
    for y in range(S):
        for x in range(0, S, 4):
            t = (x + y) / (2 * S)
            if t < 0.55:
                c = _lerp(stops[0][1], stops[1][1], t / 0.55)
            else:
                c = _lerp(stops[1][1], stops[2][1], (t - 0.55) / 0.45)
            for dx in range(4):
                if x + dx < S:
                    px[x + dx, y] = c
    mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(mask).rounded_rectangle(
        [0, 0, S - 1, S - 1], radius=224, fill=255)
    img.paste(grad, (0, 0), mask)
    d = ImageDraw.Draw(img, "RGBA")
    k = S / 512.0

    def P(*pts):
        return [(x * k, y * k) for x, y in pts]

    # speedlines
    for x1, y, x2 in [(52, 120, 190), (36, 392, 210), (330, 430, 466)]:
        d.line(P((x1, y), (x2, y)), fill=(255, 255, 255, 100),
               width=int(10 * k))
    # crescent moon
    d.ellipse([374 * k, 70 * k, 442 * k, 138 * k], fill=(255, 233, 243))
    d.ellipse([364 * k, 64 * k, 424 * k, 124 * k], fill=(59, 17, 85, 220))
    # gel-gradient A: draw on its own layer, gradient left->right
    a_layer = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    a_mask = Image.new("L", (S, S), 0)
    ImageDraw.Draw(a_mask).polygon(
        P((256, 84), (428, 428), (340, 428), (256, 238),
          (172, 428), (84, 428)), fill=255)
    gel = Image.new("RGB", (S, S))
    gp = gel.load()
    for x in range(S):
        # Match the SVG: its gradient is objectBoundingBox across
        # the A (x 84..428 of 512), reaching the pure brand colours
        # at the feet. Lerping across the whole canvas left the
        # taskbar icon visibly duller than the in-app SVG mark.
        t = min(1.0, max(0.0, (x / k - 84) / (428 - 84)))
        c = _lerp((255, 46, 99), (8, 217, 214), t)
        for y in range(0, S, 8):
            for dy in range(8):
                if y + dy < S:
                    gp[x, y + dy] = c
    a_layer.paste(gel, (0, 0), a_mask)
    img.alpha_composite(a_layer)
    d = ImageDraw.Draw(img, "RGBA")
    # play-triangle counter
    d.polygon(P((226, 330), (300, 330), (256, 238)), fill=(20, 20, 43))
    d.polygon(P((240, 306), (276, 330), (240, 354)), fill=(255, 255, 255))
    # gold sparkle
    d.polygon(P((118, 196), (128, 228), (160, 238), (128, 248),
                (118, 280), (108, 248), (76, 238), (108, 228)),
              fill=(255, 209, 102))
    if size != S:
        img = img.resize((size, size), Image.LANCZOS)
    return img


def draw_icon_small(size=256):
    """Simplified mark for <=48px: flat bg, one bold A, big counter."""
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([0, 0, S - 1, S - 1], radius=192,
                        fill=(43, 16, 85, 255))
    k = S / 512.0

    def P(*pts):
        return [(x * k, y * k) for x, y in pts]

    d.polygon(P((256, 56), (456, 456), (348, 456), (256, 224),
                (164, 456), (56, 456)), fill=(255, 46, 99, 255))
    d.polygon(P((214, 356), (298, 356), (256, 252)),
              fill=(20, 20, 43, 255))
    d.polygon(P((236, 318), (280, 356), (236, 394)),
              fill=(255, 255, 255, 255))
    return img.resize((size, size), Image.LANCZOS)


def draw_cep_icon(size=23, theme="dark", rollover=False):
    """CEP panel-tab mark: transparent ground, theme-appropriate A.

    The old set reused the dark rounded-square small mark for both
    themes and for rollover, so the light AE UI got a dark tile and
    hovering the tab changed nothing. Light theme: deep-violet A
    with a gel-pink play triangle; dark theme: gel-pink A with a
    white triangle. Rollover brightens the A and adds an accent
    ring. The counter is truly transparent (mask-punched), so the
    host's own tab colour shows through.
    """
    from PIL import Image, ImageDraw
    img = Image.new("RGBA", (S, S), (0, 0, 0, 0))
    k = S / 512.0

    def P(*pts):
        return [(x * k, y * k) for x, y in pts]

    if theme == "light":
        a_fill = (123, 47, 247, 255) if rollover else (59, 17, 85, 255)
        play_fill = (255, 46, 99, 255)
        ring = (255, 46, 99, 255)
    else:
        a_fill = (255, 126, 182, 255) if rollover else (255, 46, 99, 255)
        play_fill = (255, 255, 255, 255)
        ring = (8, 217, 214, 255)
    # A with a transparent counter, via an alpha mask.
    mask = Image.new("L", (S, S), 0)
    md = ImageDraw.Draw(mask)
    md.polygon(P((256, 56), (456, 456), (348, 456), (256, 224),
                 (164, 456), (56, 456)), fill=255)
    md.polygon(P((214, 356), (298, 356), (256, 252)), fill=0)
    layer = Image.new("RGBA", (S, S), a_fill)
    img.paste(layer, (0, 0), mask)
    d = ImageDraw.Draw(img, "RGBA")
    d.polygon(P((236, 318), (280, 356), (236, 394)), fill=play_fill)
    if rollover:
        d.rounded_rectangle([18 * k, 18 * k, 494 * k, 494 * k],
                            radius=96 * k, outline=ring,
                            width=max(2, int(22 * k)))
    return img.resize((size, size), Image.LANCZOS)


def _save_atomic(img, path, **kwargs):
    """Write via a temp sibling + replace: an interrupted generation
    (update, power loss) must not leave a half-written icon that the
    next launch mistakes for a finished one."""
    tmp = path + ".tmp"
    img.save(tmp, **kwargs)
    os.replace(tmp, path)


def make_icons():
    from PIL import Image
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(RENDERER, exist_ok=True)
    master = draw_icon()
    paths = {}
    for name, size in [("icon.png", 1024), ("icon-512.png", 512),
                       ("icon-256.png", 256), ("icon-128.png", 128)]:
        path = os.path.join(ASSETS, name)
        _save_atomic(master.resize((size, size), Image.LANCZOS),
                     path, format="PNG")
        paths[name] = path
    # Multi-size ICO: simplified mark at small sizes, full art above.
    small = [draw_icon_small(s) for s in (16, 24, 32, 48)]
    large = [master.resize((s, s), Image.LANCZOS)
             for s in (64, 128, 256)]
    ico = os.path.join(ASSETS, "icon.ico")
    _save_atomic(large[-1], ico, format="ICO",
                 append_images=small + large[:-1])
    paths["icon.ico"] = ico
    fav_ico = os.path.join(RENDERER, "favicon.ico")
    _save_atomic(small[3], fav_ico, format="ICO",
                 append_images=[small[0], small[2]])
    paths["favicon.ico"] = fav_ico
    fav_png = os.path.join(RENDERER, "favicon.png")
    _save_atomic(draw_icon_small(64), fav_png, format="PNG")
    paths["favicon.png"] = fav_png
    # apple-touch-icon is specified at 180x180; the pages pointed it
    # at the 64px favicon, so home-screen/bookmark icons upscaled
    # mush. Full artwork at 180 (legible, unlike the small mark).
    touch = os.path.join(RENDERER, "apple-touch-icon.png")
    _save_atomic(master.resize((180, 180), Image.LANCZOS), touch,
                 format="PNG")
    paths["apple-touch-icon.png"] = touch
    # macOS icon: native icons sit in an ~824/1024 rounded body
    # with transparent margin; the full-bleed master rendered
    # noticeably larger than every neighbour in the Dock.
    mac = Image.new("RGBA", (1024, 1024), (0, 0, 0, 0))
    body = master.resize((824, 824), Image.LANCZOS)
    mac.alpha_composite(body, (100, 100))
    mac_path = os.path.join(ASSETS, "icon-mac.png")
    _save_atomic(mac, mac_path, format="PNG")
    paths["icon-mac.png"] = mac_path
    # AE CEP panel-tab icons: distinct light/dark/rollover marks
    # (draw_cep_icon), legible at 23px on either AE UI theme.
    cep_dir = cep_images_dir()
    os.makedirs(cep_dir, exist_ok=True)
    for name, size in CEP_ICONS:
        theme, rollover = CEP_VARIANTS[name]
        path = os.path.join(cep_dir, name)
        _save_atomic(draw_cep_icon(size, theme, rollover), path,
                     format="PNG")
        paths[name] = path
    return paths


_EXPECTED = (("icon.png", b"\x89PNG"), ("icon-512.png", b"\x89PNG"),
             ("icon-256.png", b"\x89PNG"), ("icon-128.png", b"\x89PNG"),
             ("icon-mac.png", b"\x89PNG"),
             ("icon.ico", b"\x00\x00\x01\x00"))
# Exact pixel sizes / ICO entries a complete set must carry.
_EXPECTED_PNG = (("icon.png", 1024), ("icon-512.png", 512),
                 ("icon-256.png", 256), ("icon-128.png", 128),
                 ("icon-mac.png", 1024))
_EXPECTED_ICO_SIZES = {(16, 16), (24, 24), (32, 32), (48, 48),
                       (64, 64), (128, 128), (256, 256)}
_EXPECTED_FAVICON_SIZES = {(16, 16), (32, 32), (48, 48)}


def _icons_complete():
    """Every generated icon present and plausibly intact.

    ensure_icons used to check only icon.ico, so a deleted/corrupt
    favicon or icon.png (interrupted generation, partial update)
    was never recreated and the app kept a broken/missing icon.
    """
    for name, magic in _EXPECTED:
        path = os.path.join(ASSETS, name)
        try:
            with open(path, "rb") as fh:
                if fh.read(len(magic)) != magic:
                    return False
            if os.path.getsize(path) < 200:
                return False
        except OSError:
            return False
    for name, magic in (("favicon.ico", b"\x00\x00\x01\x00"),
                        ("favicon.png", b"\x89PNG"),
                        ("apple-touch-icon.png", b"\x89PNG")):
        path = os.path.join(RENDERER, name)
        try:
            with open(path, "rb") as fh:
                if fh.read(len(magic)) != magic:
                    return False
            if os.path.getsize(path) < 100:
                return False
        except OSError:
            return False
    # CEP panel icons likewise: the manifest references them, so a
    # missing one must trigger regeneration, not a generic AE icon.
    for name, _size in CEP_ICONS:
        path = os.path.join(cep_images_dir(), name)
        try:
            with open(path, "rb") as fh:
                if fh.read(4) != b"\x89PNG":
                    return False
        except OSError:
            return False
    # Magic bytes + a size floor are not integrity: a half-written PNG
    # (interrupted generation) keeps both and passed as "complete",
    # so the broken icon was never repaired. Decode-verify every file
    # and pin the exact sizes when Pillow is available (it is wherever
    # generation could run; without it the magic check above stands).
    try:
        from PIL import Image
    except Exception:
        return True
    try:
        for name, size in _EXPECTED_PNG:
            with Image.open(os.path.join(ASSETS, name)) as img:
                img.verify()
            with Image.open(os.path.join(ASSETS, name)) as img:
                if img.size != (size, size):
                    return False
        with Image.open(os.path.join(RENDERER, "favicon.png")) as img:
            img.verify()
        with Image.open(os.path.join(RENDERER, "favicon.png")) as img:
            if img.size != (64, 64):
                return False
        with Image.open(os.path.join(RENDERER,
                                     "apple-touch-icon.png")) as img:
            img.verify()
        with Image.open(os.path.join(RENDERER,
                                     "apple-touch-icon.png")) as img:
            if img.size != (180, 180):
                return False
        # ICO directory entries are not integrity either: payload
        # corruption keeps the header/directory (and the sizes set)
        # while individual frames no longer decode. Load every
        # expected frame, like verify() does for the PNGs.
        for path, sizes in (
                (os.path.join(ASSETS, "icon.ico"),
                 _EXPECTED_ICO_SIZES),
                (os.path.join(RENDERER, "favicon.ico"),
                 _EXPECTED_FAVICON_SIZES)):
            with Image.open(path) as img:
                if not sizes <= set(img.info.get("sizes", ())):
                    return False
                for size in sizes:
                    img.size = size
                    img.load()
        for name, size in CEP_ICONS:
            path = os.path.join(cep_images_dir(), name)
            with Image.open(path) as img:
                img.verify()
            with Image.open(path) as img:
                if img.size != (size, size):
                    return False
    except Exception:
        return False
    return True


def ensure_icons():
    """Generate when any icon is missing/corrupt (first run, repair)."""
    if _icons_complete():
        return os.path.join(ASSETS, "icon.ico")
    try:
        return make_icons()["icon.ico"]
    except Exception:
        return None


if __name__ == "__main__":
    for name, path in make_icons().items():
        print(name, path, os.path.getsize(path))
