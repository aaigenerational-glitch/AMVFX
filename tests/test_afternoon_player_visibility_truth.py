"""Desktop preview players pause when nobody is watching them.

Regression: goto() paused the hero video off Home, but not the
Generate/Relight preview players. Leaving Relight while it played
kept stepping frames and firing a live-relight engine render per
frame indefinitely (Loop on by default), competing with the work
the user switched to; a Generate video kept its audio playing in a
section where Space no longer targets it. A hidden/minimised
window did the same (Page Visibility: document.hidden). Players
now pause on section leave and on window hide, keep their place,
and say so in the section status; no auto-resume.
"""
import json
import os
import shutil
import subprocess

import pytest

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


def _pause_js():
    start = JS.index("let sectionPlayers")
    end = JS.index("function goto(section)")
    return JS[start:end]


