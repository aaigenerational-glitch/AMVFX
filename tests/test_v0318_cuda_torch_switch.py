import pathlib, pytest
from amvfx import devices, gpu_probe, settings
ROOT=pathlib.Path(__file__).resolve().parents[1]
def facts(torch=None,onnx=None,driver="560.94"):
 return {"nvidia":{"present":True,"name":"NVIDIA GeForce GTX 1660 SUPER","vram_gb":6.0,"driver":driver,"compute_cap":"7.5","gpus":[{"name":"NVIDIA GeForce GTX 1660 SUPER","vram_gb":6.0,"driver":driver,"compute_cap":"7.5"}]},
 "torch":torch or {"installed":True,"version":"2.9.0+cpu","cuda_build":None,"cuda_available":False,"arch_list":[],"verified":None},
 "onnx":onnx or {"installed":True,"version":"1.23","providers":["CPUExecutionProvider"],"usable":{}},
 "env":{},"python":r"C:\AMVFX\.venv\Scripts\python.exe","platform":"win32"}
def test_driver_matched_wheel_generic():
 assert gpu_probe.cuda_wheel_index("560.94").endswith("cu126")
 assert gpu_probe.cuda_wheel_index("580.00").endswith("cu128")
 assert gpu_probe.cuda_wheel_index("551.00").endswith("cu121")
 assert gpu_probe.arch_compatible("sm_75",["sm_70","compute_75"])
 assert gpu_probe.arch_compatible("sm_89",["sm_86"])
 assert not gpu_probe.arch_compatible("sm_75",["sm_80"])
def test_onnx_blocker_has_install_action():
 d=gpu_probe.diagnose(facts(torch={"installed":True,"version":"2.8+cu126","cuda_build":"12.6","cuda_available":True,"arch_list":["sm_75"],"verified":True}))
 assert any(b.get("action")=="install-cuda-torch" and "onnxruntime" in b["cause"] for b in d["blockers"])
 assert "ONNX still on CPU" in d["headline"]
def test_cpu_pin_no_torch_blocker():
 d=gpu_probe.diagnose(facts(onnx={"installed":True,"version":"1","providers":["DmlExecutionProvider","CPUExecutionProvider"],"usable":{}}),torch_preference="cpu")
 assert not d["blockers"] and "pinned to CPU" in d["headline"]
def test_torch_switch_matrix():
 assert devices.select_torch_device("auto",True,False,"cpu")[0]=="cpu"
 assert devices.select_torch_device("auto",True,False,"cuda")[0]=="cuda"
 dev,info=devices.select_torch_device("cpu",True,False,"cuda"); assert dev=="cpu" and "overridden" in info["fallback_reason"]
 dev,info=devices.select_torch_device("auto",False,False,"cuda"); assert dev=="cpu" and "CUDA requested" in info["fallback_reason"]
 with pytest.raises(ValueError): devices.validate_torch_preference("gpu")
def test_settings_roundtrip():
 assert settings.DEFAULT_SETTINGS["torch_device"]=="auto"
 w=[]; out=settings.validate_settings({"torch_device":"CUDA"},w); assert out["torch_device"]=="cuda"
def test_install_force_and_fail(monkeypatch):
 calls=[]
 monkeypatch.setattr(gpu_probe,"nvidia_smi_probe",lambda: facts()["nvidia"])
 monkeypatch.setattr(gpu_probe,"_pip_install",lambda cmd,*a,**k: calls.append(cmd))
 class R: stdout='{"cuda_build":null,"available":false,"verified":false,"name":"x","providers":[],"python":"py","torch_version":"2.9.0+cpu","distributions":{"torch":"2.9.0","onnxruntime":"1.23.0"}}'; stderr=""
 monkeypatch.setattr(gpu_probe.subprocess,"run",lambda *a,**k: R())
 with pytest.raises(RuntimeError,match="verification failed"): gpu_probe.install_cuda_torch()
 assert "--force-reinstall" in calls[0] and calls[0][-1].endswith("cu126")
 assert len(calls)==1  # torch verify fails first; ONNX untouched
def test_builds_and_ui_pins():
 rows=gpu_probe.builds(facts()); assert rows[0]["name"]=="python" and rows[1]["build"]=="cpu"
 app=(ROOT/"desktop/renderer/app.js").read_text(); main=(ROOT/"desktop/main.js").read_text()
 for needle in ('data-seg="torch-device"','torch_device: S.settings.torch_device','restart-engine','Installed builds','Install CUDA runtime'): assert needle in app
 assert 'ipcMain.handle("restart-engine"' in main and "PYTHONPATH" in main
