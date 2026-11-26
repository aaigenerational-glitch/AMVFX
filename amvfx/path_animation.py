"""Camera-path animation math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/lighting.py and amvfx/motion_path.py (the add-on
ships standalone, so it re-implements the keyframing inline; the values
must match, which tests/test_path_animation.py pins down).

How the add-on animates the AMVFX camera along an AMVFX_MotionPath
curve (Blender manual, Follow Path constraint + Path Animation):

- the curve becomes a path (``use_path = True``) with
  ``path_duration = frames`` — the number of frames the move takes,
  and the maximum value of the curve's Evaluation Time;
- Evaluation Time is keyframed 0 at ``start_frame`` and ``frames`` at
  ``start_frame + frames - 1`` — eval_time is the parametric position
  along the curve in frames (API docs: float, "position is evaluated
  by dividing by the Path Length value"), so 0 is the path start and
  ``frames`` is the path end;
- the two keyframes are LINEAR, so the camera travels at a constant
  speed — ease in/out is an edit the user makes in the Graph Editor,
  not a default;
- a Follow Path constraint puts the camera on the curve and a Locked
  Track constraint (track -Z, lock Y) keeps it aimed at the plate
  centre — the manual's flying-camera recipe ("Follow Path works well
  with Locked Track"). The camera's own location is zeroed first: a
  Follow Path owner's location is used as an offset from its position
  on the path, so a non-zero location would shift the camera off the
  curve. Locked Track aims exactly here because every AMVFX path lies
  in the y=0 plane and the aim target is the plate centre (0, 0, 0),
  i.e. in the plane perpendicular to the locked Y axis through the
  camera (the manual's compass-plane caveat does not apply).

``path_keyframes`` returns the (frame, eval_time) pairs the add-on
inserts; ``eval_time_at`` is the same ramp evaluated at any frame, so
tests (and the add-on) agree on where the camera is mid-move.
"""

DEFAULT_START_FRAME = 1
DEFAULT_FRAMES = 48  # a 2-second move at 24 fps — AMV clips are short


def _check(start_frame, frames):
    if start_frame < 1:
        raise ValueError(
            f"start_frame must be >= 1, got {start_frame}")
    if frames < 2:
        raise ValueError(
            f"frames must be >= 2 (a move needs a start and an end), "
            f"got {frames}")


def path_keyframes(start_frame=DEFAULT_START_FRAME,
                   frames=DEFAULT_FRAMES):
    """Evaluation-Time keyframes for a camera move along a path.

    Returns [(start_frame, 0.0), (end_frame, float(frames))] — the
    camera is at the path start on the first frame and at the path end
    on the last frame.
    """
    _check(start_frame, frames)
    end_frame = start_frame + frames - 1
    return [(start_frame, 0.0), (end_frame, float(frames))]


def eval_time_at(frame, start_frame=DEFAULT_START_FRAME,
                 frames=DEFAULT_FRAMES):
    """Evaluation Time at ``frame`` on the linear keyframe ramp.

    0.0 before the move starts, ``frames`` once it has ended, linear
    in between — the constant-speed ramp the LINEAR keyframes produce.
    """
    _check(start_frame, frames)
    if frame <= start_frame:
        return 0.0
    end_frame = start_frame + frames - 1
    if frame >= end_frame:
        return float(frames)
    return float(frames) * (frame - start_frame) / (end_frame - start_frame)
