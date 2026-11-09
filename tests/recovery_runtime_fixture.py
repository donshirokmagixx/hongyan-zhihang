"""Disposable coordinator for process-death recovery; no simulator imports."""
from pathlib import Path
import json
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.engine import Runtime
from autms_runtime.capture_session import CaptureSession

def factory(workspace,root,mid,rid,session,**kwargs):
    return CaptureSession(workspace,root,mid,rid,session,**kwargs,handshake=True,
        command=[sys.executable,'-u',str(ROOT/'tests/recovery_worker_fixture.py'),str(root),mid,rid,kwargs['worker_id']])

runtime=Runtime(ROOT,sys.argv[1])
runtime.capture_session_factory=factory
mission=runtime.create(dict(text='施工路口',parser='offline',budget={'maxSensorFrames':2}))
runtime.start(mission['id'])
print(json.dumps(dict(missionId=mission['id'])),flush=True)
while True: time.sleep(.1)
