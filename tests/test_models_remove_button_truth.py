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


def test_remove_button_carries_name_state_and_size():
    m = re.search(r"<button[^>]*data-remove-model=[^>]*>", JS)
    assert m, "remove button not found"
    tag = m.group(0)
    assert "data-name=" in tag, tag
    assert "data-state=" in tag, tag
    assert "data-size=" in tag, tag
    assert 'aria-label="Remove ' in tag, tag


def test_remove_confirm_names_model_with_fallback():
    # Confirm names the model (never "undefined": falls back to the id)
    # and what is being deleted -- partial vs installed, on-disk size.
    assert "b.dataset.name || b.dataset.removeModel" in JS
    seg = JS.split("b.dataset.name || b.dataset.removeModel")[0][-400:]
    assert "partial download" in seg and "fmtSize" in seg


def test_model_action_buttons_have_per_model_names():
    # Repeated bare "Install"/"Remove" buttons are indistinguishable
    # to a screen reader; each carries its model's name.
    assert JS.count('aria-label="') >= 5
    assert 'aria-label="${action} ${esc(m.name)}"' in JS
    assert 'aria-label="Clean up stale partials for ${esc(m.name)}"' in JS
    assert 'aria-label="Install ${esc(m.repo)}"' in JS
