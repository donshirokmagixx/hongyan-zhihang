"""Synthetic activated worker retaining its lock until the test releases it."""
import json
import os
from pathlib import Path
import sys
import time
ROOT=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(ROOT))
from autms_runtime.data_lock import DataLock

root,mid,rid,worker_id=sys.argv[1:]
folder=Path(root)/'missions'/mid
if json.loads(sys.stdin.readline())!=dict(kind='activate',workerId=worker_id):
    raise SystemExit(2)
with DataLock(folder/'capture.lock'):
    print(json.dumps(dict(kind='ready',workerId=worker_id,pid=os.getpid(),missionId=mid,runId=rid)),flush=True)
    request=json.loads(sys.stdin.readline())
    observation=folder/'observations'/'obs-partial'
    observation.mkdir(parents=True)
    (observation/'rgb.png').write_bytes(b'partial-data')
    (folder/'worker-active.json').write_text(json.dumps(dict(pid=os.getpid(),requestId=request['requestId'])))
    deadline=time.monotonic()+15
    while not (folder/'release-worker').exists() and time.monotonic()<deadline:
        time.sleep(.03)
