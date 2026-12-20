import numpy as np
from amvfx import pass_tools
def test_45_ops_all_run():
    assert len(pass_tools.OPS) == 45
    a = np.random.default_rng(1).random((20, 30, 3), dtype=np.float32)
    g = a[..., 0]
    for op_id in pass_tools.OPS:
        assert pass_tools.apply_op(a, op_id).size
        assert pass_tools.apply_op(g, op_id).size
def test_apply_to_job(tmp_path):
    from tests.test_alpha_bypass_plate import _job
    job = _job(tmp_path)
    r = pass_tools.apply_to_job(job, "alpha", "erode")
    assert r["frames"] == 1
    import os
    assert os.path.isfile(os.path.join(r["out_dir"], "frame_0000.png"))
