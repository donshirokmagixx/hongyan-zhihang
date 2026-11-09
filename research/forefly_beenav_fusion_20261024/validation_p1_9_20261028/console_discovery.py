"""One bounded read-only console capability query, no flight/control RPC."""
import importlib.util
import json
import os
from pathlib import Path
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
import autms_runtime.executor_server  # scoped SQLite DLL bootstrap for the native SDK environment
from autms_runtime.data_lock import DataLock
from autms_runtime.environment_evidence import evidence_root
from autms_runtime.environment_probe import service_health,scene_process
from autms_runtime.maintenance import marker_path,write_marker
from autms_runtime.process_identity import identity

folder=Path(__file__).resolve().parent
spec=importlib.util.spec_from_file_location('snapshot',folder.parent/'validation_p1_6_20261026/snapshot.py')
snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
(folder/'baseline.json').write_text(json.dumps(snap.snapshot(),ensure_ascii=False,indent=2),encoding='utf-8')
log=ROOT/'A_No_CNN 150K/CityEnviron/WindowsNoEditor/CityEnviron/Saved/Logs/CityEnviron.log'
with DataLock(evidence_root(ROOT)/'probe.lock'):
    marker=marker_path(ROOT)
    if marker.exists():raise ValueError('Maintenance already owned')
    job=uuid.uuid4().hex
    write_marker(ROOT,dict(jobId=job,kind='readonly_environment_probe',phase='component_capability',workspace=str(ROOT),ownerIdentity=identity(os.getpid())))
    before=service_health(ROOT);scene=scene_process(ROOT)
    assert before['runtime']['maintenance'] is True
    import airsim
    client=airsim.MultirotorClient(timeout_value=12)
    state=client.getMultirotorState()
    assert int(state.landed_state)==0 and client.isApiControlEnabled() is False
    offset=log.stat().st_size
    command='obj list class=BP_FlyingPawn_C'
    reply=client.simRunConsoleCommand(command)
    time.sleep(.4)
    with log.open('rb') as stream:
        stream.seek(offset);raw=stream.read(512*1024+1)
    assert len(raw)<=512*1024
    after=service_health(ROOT)
    assert scene_process(ROOT)==scene and all(before[n]['instanceId']==after[n]['instanceId'] for n in ('runtime','executor'))
    (folder/'console_discovery.log').write_bytes(raw)
    (folder/'console_discovery.json').write_text(json.dumps(dict(command=command,rpcReply=reply,logOffset=offset,logBytes=len(raw),scene=scene,controlApplied=False),ensure_ascii=False,indent=2),encoding='utf-8')
    marker.unlink()
    print(raw.decode('utf-8',errors='replace'))
