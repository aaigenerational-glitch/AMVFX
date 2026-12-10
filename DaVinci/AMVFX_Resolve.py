"""AMVFX for DaVinci Resolve.

Copy this file into Resolve's Scripts/Utility folder
(Workspace > Scripts > Utility), then run it from Workspace > Scripts.
It asks for an AMVFX job folder and imports every pass sequence
(source, alpha, depth, normal, basecolor, roughness, specular,
metallic, ao, relit) into a media-pool bin named after the job, ready
for Fusion node work or timeline stacking.

Resolve scripting API: uses the standard `DaVinciResolveScript`
module when run inside Resolve; outside Resolve it prints the plan
(dry-run) so the import list can be checked anywhere.
"""
import glob
import os
import sys

PASSES = ["source", "relit", "alpha", "depth", "normal", "basecolor",
          "roughness", "specular", "metallic", "ao"]


def job_sequences(job_dir):
    """Return [(pass_name, first_frame_path)] for passes present."""
    out = []
    for name in PASSES:
        frames = sorted(glob.glob(os.path.join(job_dir, name,
                                               "frame_*.png")))
        if frames:
            out.append((name, frames[0]))
    exr = sorted(glob.glob(os.path.join(job_dir, "exr", "frame_*.exr")))
    if exr:
        out.append(("exr", exr[0]))
    return out


def main(job_dir=None):
    if not job_dir:
        job_dir = os.environ.get("AMVFX_JOB_DIR", "")
    if not job_dir and len(sys.argv) > 1:
        job_dir = sys.argv[1]
    if not job_dir:
        print("AMVFX Resolve: set AMVFX_JOB_DIR or pass a job folder.")
        return 1
    sequences = job_sequences(job_dir)
    if not sequences:
        print(f"AMVFX Resolve: no pass sequences in {job_dir}")
        return 1
    try:
        import DaVinciResolveScript as dvr
        resolve = dvr.scriptapp("Resolve")
    except Exception:
        resolve = None
    if resolve is None:
        print("AMVFX Resolve (dry-run, Resolve API not available) "
              f"would import into bin '{os.path.basename(job_dir)}':")
        for name, first in sequences:
            print(f"  {name}: {first}")
        return 0
    project = resolve.GetProjectManager().GetCurrentProject()
    pool = project.GetMediaPool()
    root = pool.GetRootFolder()
    bin_name = "AMVFX_" + os.path.basename(os.path.normpath(job_dir))
    folder = pool.AddSubFolder(root, bin_name)
    pool.SetCurrentFolder(folder)
    clips = pool.ImportMedia([first for _name, first in sequences])
    print(f"AMVFX Resolve: imported {len(clips or [])} sequences "
          f"into bin {bin_name}")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
