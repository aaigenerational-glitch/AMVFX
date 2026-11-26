"""Subject-path animation math for the AMVFX Blender
scene-planning tools.

Pure stdlib (no bpy), so the Gradio app, the CLI and the tests can use
it — the Blender add-on calls the same values through the same
convention as amvfx/path_animation.py, amvfx/lighting.py and
amvfx/subject_path.py (the add-on ships standalone, so it re-implements
the keyframing inline; the values must match, which
tests/test_subject_animation.py pins down).

How the add-on animates the subject along an AMVFX_SubjectPath curve
(Blender manual, Follow Path constraint + Path Animation) — the actor
half of the camera animation in amvfx/path_animation.py:

- the animated subject is the first marker, ``AMVFX_Subject_00``: the
  other markers stay where they were sampled, as blocking reference —
  only marker 00 travels the move, so the subject's cross plays in
  the timeline against the camera's move on the same stage;
- the curve becomes a path (``use_path = True``) with
  ``path_duration = frames`` — the number of frames the move takes,
  and the maximum value of the curve's Evaluation Time;
- Evaluation Time is keyframed 0 at ``start_frame`` and ``frames`` at
  ``start_frame + frames - 1`` — eval_time is the parametric position
  along the curve in frames, so 0 is the path start and ``frames`` is
  the path end; the two keyframes are LINEAR, so the subject travels
  at a constant speed — ease in/out is an edit the user makes in the
  Graph Editor, not a default. This is the same ramp as
  amvfx/path_animation.py, and the two functions below delegate to it
  so the camera and the subject can never disagree about what a
  frame count means;
- a Follow Path constraint puts the marker on the curve with
  ``use_curve_follow`` ON — the opposite of the camera, which uses
  curve-follow off + a Locked Track aim at the plate. The subject has
  no aim target: it faces where it travels, and curve-follow is how
  the constraint does that. The manual's rule: with Follow Curve the
  owner's Y axis aligns with the curve's direction when the owner is
  in its rest state aligned with the global Y axis — so the add-on
  clears the marker's rotation to identity first (the manual's Alt-R
  advice). Note the honest difference from the static markers: those
  face travel with their -Z axis (``to_track_quat('-Z', 'Y')`` in
  build_subject_path), while the animated marker's Y axis rides the
  travel direction. For a PLAIN_AXES empty that is a label difference,
  not a visible one — but the two conventions are not the same, and
  the guide says so;
- the marker's own location is zeroed first, exactly as the camera's
  is: a Follow Path owner's location is used as an offset from its
  position on the path (manual), so a non-zero location would shift
  the subject off the curve.

``subject_keyframes`` returns the (frame, eval_time) pairs the add-on
inserts; ``subject_eval_time_at`` is the same ramp evaluated at any
frame, so tests (and the add-on) agree on where the subject is
mid-move.
"""
from amvfx import path_animation

SUBJECT_MARKER_NAME = "AMVFX_Subject_00"
SUBJECT_FOLLOW_CONSTRAINT_NAME = "AMVFX_FollowPath"

DEFAULT_START_FRAME = path_animation.DEFAULT_START_FRAME
DEFAULT_FRAMES = path_animation.DEFAULT_FRAMES


def subject_keyframes(start_frame=DEFAULT_START_FRAME,
                      frames=DEFAULT_FRAMES):
    """Evaluation-Time keyframes for a subject move along its path.

    Returns [(start_frame, 0.0), (end_frame, float(frames))] — the
    subject is at the path start on the first frame and at the path
    end on the last frame. Same ramp as the camera move
    (path_animation.path_keyframes), so a subject move and a camera
    move with the same frame count stay in step.
    """
    return path_animation.path_keyframes(start_frame=start_frame,
                                         frames=frames)


def subject_eval_time_at(frame, start_frame=DEFAULT_START_FRAME,
                         frames=DEFAULT_FRAMES):
    """Evaluation Time at ``frame`` on the linear keyframe ramp.

    0.0 before the move starts, ``frames`` once it has ended, linear
    in between — the constant-speed ramp the LINEAR keyframes produce.
    """
    return path_animation.eval_time_at(frame, start_frame=start_frame,
                                       frames=frames)
