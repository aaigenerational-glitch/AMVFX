"""Desktop Models remove-button truth.

The Remove button template closed the tag before ``data-name``:
``<button data-remove-model="id"> data-name="Name">Remove</button>``.
So the button visibly read ``data-name="..." >Remove`` and the
confirm dialog read "Remove undefined from the local model cache?"
-- the one destructive action in the Models tab never named what it
was about to delete.
"""
import os
import re

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()
HTML = open(os.path.join(ROOT, "desktop/renderer/index.html")).read()


def test_no_attribute_outside_its_tag():
    # `"> attr="` anywhere in a template means an attribute was typed
    # after the closing bracket and renders as visible text instead.
    for src, name in ((JS, "app.js"), (HTML, "index.html")):
        bad = [ln.strip() for ln in src.splitlines()
               if re.search(r'">\s+[a-z][a-z-]*="', ln)]
        assert not bad, (name, bad)


