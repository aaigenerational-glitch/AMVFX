"""Evening small fix: desktop/installer favicon truth.

- Both renderer pages declared the ICO favicon sizes="any", but
  make_icons packs exactly 16/32/48 into favicon.ico. The HTML
  standard says sizes must not claim sizes the file does not
  contain, and Chrome treats a sizes="any" ICO as at least as
  good a match as the SVG, so the SVG favicon was never used.
- The SVG link pointed at the full icon.svg artwork (speedlines,
  moon, sparkle, gradient A) -- the detail make_icons.py keeps
  out of <=48px icons because it turns to mush at tab size. The
  simplified icon-small.svg is the small-size mark, and the
  Pages site already uses it as its favicon.
- The in-page brand mark stays the full artwork.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))


def _read(*parts):
    with open(os.path.join(ROOT, *parts), encoding="utf-8") as f:
        return f.read()


PAGES = (("desktop", "renderer", "index.html"),
         ("desktop", "renderer", "installer.html"))


def test_version_pins():
    assert _read("VERSION").strip() == "0.318.0"
    assert '__version__ = "0.318.0"' in _read("amvfx", "__init__.py")
    assert '"version": "0.318.0"' in _read("desktop", "package.json")
    assert "## v0.295.0" in _read("CHANGELOG.md")


if __name__ == "__main__":
    test_ico_favicon_declares_only_the_sizes_it_contains()
    test_svg_favicon_is_the_small_mark_not_full_artwork()
    test_version_pins()
    print("evening favicon truth: all checks passed")
