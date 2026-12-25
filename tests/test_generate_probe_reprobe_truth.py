"""Generate preflight probe must stay truthful after the pick.

Regressions: the probe ran only when a clip was picked, so changing
trim, max width, profile/device or any Output Module control left a
stale "preflight OK" (old trimmed estimate, old output folder) on
screen for a request Generate would run differently; and the probe
read trim/max-width with bare Number(), so a cleared field probed
as 0 ("whole clip / source width") and painted OK for a request
Generate itself refuses. CRF/Export FPS were likewise never part
of the readiness the status line claimed.
"""
import os

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
JS = open(os.path.join(ROOT, "desktop/renderer/app.js")).read()


