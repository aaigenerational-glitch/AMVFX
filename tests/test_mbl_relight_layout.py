"""Relight layout contract. v0.253.0 deliberately re-tagged the
old bottom tool chain (Subject/Light/Matte/Lens/Camera/Post +
All tools) into tabbed Tools at the top of the tools column:
Lights/Colour/Effects/Matte/Lens/Post/Export, default Lights."""
import os
ROOT = os.path.join(os.path.dirname(__file__), "..")
def read(*p): return open(os.path.join(ROOT, *p)).read()
