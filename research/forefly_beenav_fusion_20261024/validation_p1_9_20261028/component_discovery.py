"""Bounded experiment with a fixed read-only GETALL allowlist."""
import json
import os
from pathlib import Path
import sys
import time
import uuid
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from autms_runtime.data_lock import DataLock
from autms_runtime.environment_evidence import evidence_root
from autms_runtime.environment_probe import service_health,scene_process
from autms_runtime.maintenance import marker_path,write_marker
from autms_runtime.process_identity import identity
actor='/Game/Main_CityEnvironment.Main_CityEnvironment:PersistentLevel.SimpleFlight'
queries=[('Actor','RootComponent'),('Actor','bActorEnableCollision')]+[
    ('SceneComponent',v) for v in ('AttachParent','RelativeLocation','RelativeRotation','RelativeScale3D','bAbsoluteLocation','bAbsoluteRotation','bAbsoluteScale')]+[
    ('StaticMeshComponent',v) for v in ('StaticMesh','BodyInstance','bUseDefaultCollision')]+[
    ('RotatingMovementComponent',v) for v in ('UpdatedComponent','RotationRate','PivotTranslation','bRotationInLocalSpace')]
folder=Path(__file__).resolve().parent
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
    results=[]
    for cls,field in queries:
        command='getall '+cls+' '+field+(' NAME=SimpleFlight' if cls=='Actor' else ' OUTER='+actor)
        offset=log.stat().st_size
        reply=client.simRunConsoleCommand(command)
        time.sleep(.15)
        with log.open('rb') as stream:
            stream.seek(offset);raw=stream.read(512*1024+1)
        assert len(raw)<=512*1024
        results.append(dict(command=command,rpcReply=reply,logOffset=offset,log=raw.decode('utf-8',errors='strict')))
    after=service_health(ROOT)
    assert scene_process(ROOT)==scene and all(before[n]['instanceId']==after[n]['instanceId'] for n in ('runtime','executor'))
    (folder/'component_discovery.json').write_text(json.dumps(dict(queries=results,scene=scene,controlApplied=False),ensure_ascii=False,indent=2),encoding='utf-8')
    marker.unlink()
    print(json.dumps(results,ensure_ascii=True))
