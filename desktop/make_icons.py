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
        c = _lerp((255, 46, 99), (8, 217, 214), x / S)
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


def make_icons():
    from PIL import Image
    os.makedirs(ASSETS, exist_ok=True)
    os.makedirs(RENDERER, exist_ok=True)
    master = draw_icon()
    paths = {}
    for name, size in [("icon.png", 1024), ("icon-512.png", 512),
                       ("icon-256.png", 256), ("icon-128.png", 128)]:
        path = os.path.join(ASSETS, name)
        master.resize((size, size), Image.LANCZOS).save(path)
        paths[name] = path
    # Multi-size ICO: simplified mark at small sizes, full art above.
    small = [draw_icon_small(s) for s in (16, 24, 32, 48)]
    large = [master.resize((s, s), Image.LANCZOS)
             for s in (64, 128, 256)]
    ico = os.path.join(ASSETS, "icon.ico")
    large[-1].save(ico, format="ICO", append_images=small + large[:-1])
    paths["icon.ico"] = ico
    fav_ico = os.path.join(RENDERER, "favicon.ico")
    small[3].save(fav_ico, format="ICO",
                  append_images=[small[0], small[2]])
    paths["favicon.ico"] = fav_ico
    fav_png = os.path.join(RENDERER, "favicon.png")
    draw_icon_small(64).save(fav_png)
    paths["favicon.png"] = fav_png
    return paths


_EXPECTED = (("icon.png", b"\x89PNG"), ("icon-512.png", b"\x89PNG"),
             ("icon-256.png", b"\x89PNG"), ("icon-128.png", b"\x89PNG"),
             ("icon.ico", b"\x00\x00\x01\x00"))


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
                        ("favicon.png", b"\x89PNG")):
        path = os.path.join(RENDERER, name)
        try:
            with open(path, "rb") as fh:
                if fh.read(len(magic)) != magic:
                    return False
            if os.path.getsize(path) < 100:
                return False
        except OSError:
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
