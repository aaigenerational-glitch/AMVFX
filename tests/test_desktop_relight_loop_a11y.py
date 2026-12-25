"""Desktop Anime Relight animation-loop id collision + slider readouts.

Regression: the player Loop checkbox and the animation Loop <select>
both carried id="rel-loop", so getElementById returned the checkbox
and sliderSettings sent loop:"on" -- the backend dropped it and
ping-pong animation was unreachable from the desktop. The select is
now rel-anim-loop; the player keeps rel-loop.
"""
import collections
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def test_no_duplicate_ids_in_renderer():
    ids = re.findall(r'id="([^"]+)"', HTML)
    dupes = [i for i, c in collections.Counter(ids).items() if c > 1]
    assert dupes == []


def test_js_id_refs_exist_in_html():
    ids = set(re.findall(r'id="([^"]+)"', HTML))
    # v0.253.0 Relight Studio builds its chrome (tabs, light list,
    # overlays, timeline) in JS; ids it creates via innerHTML or
    # .id assignment exist just as surely as static HTML ids.
    ids |= set(re.findall(r'id=\\"([a-z0-9-]+)\\"', JS))
    ids |= set(re.findall(r'id="([a-z0-9-]+)"', JS))
    ids |= set(re.findall(r'\.id = "([a-z0-9-]+)"', JS))
    refs = set(re.findall(r'\$\("([a-z0-9-]+)"\)', JS))
    # slider readouts are addressed as id + "-value" dynamically
    assert sorted(r for r in refs if r not in ids) == []


