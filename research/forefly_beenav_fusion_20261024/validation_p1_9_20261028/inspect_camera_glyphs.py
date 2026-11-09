"""Supplement the frozen envelope with current, bounded camera glyph reads."""
import hashlib
import json
import os
from pathlib import Path
import re
import sys
import uuid
ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from autms_runtime import vehicle_envelope_probe as probe
from autms_runtime.environment_scene_probe import _body
from autms_runtime.camera_geometry import compare_poses
from autms_runtime.vehicle_components import _lines,_body_instance

folder=Path(__file__).resolve().parent
source_root=probe.evidence_root(ROOT)
reference=json.loads((source_root/'latest.json').read_text(encoding='utf-8'))
source=source_root/reference['id']
raw=(source/'dossier.json').read_bytes()
assert hashlib.sha256(raw).hexdigest()==reference['artifactSha256']
dossier=json.loads(raw)
components=json.loads((source/'components.json').read_text(encoding='utf-8'))
with probe.DataLock(probe.environment_root(ROOT)/'probe.lock'):
    marker=probe.marker_path(ROOT)
    if marker.exists():raise ValueError('Maintenance already owned')
    job=uuid.uuid4().hex;owner=probe.identity(os.getpid())
    probe.write_marker(ROOT,dict(jobId=job,kind='readonly_environment_probe',phase='camera_glyph_review',workspace=str(ROOT),ownerIdentity=owner))
    before=probe.service_health(ROOT);scene=probe.scene_process(ROOT)
    assert scene==dossier['sceneProcessIdentity'] and before['runtime']['maintenance'] is True
    import airsim
    client=airsim.MultirotorClient(timeout_value=12)
    body_before=_body(client)
    log=ROOT/probe.LOG_PATH
    queries=[];facts={}
    for name,reference_child in sorted(components['childActorReferences'].items()):
        path=reference_child['objectPath']
        assert re.fullmatch(r'/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.BP_PIPCamera_C_[0-9]+',path)
        values={}
        for field in ('StaticMesh','BodyInstance','bHiddenInGame','bVisible'):
            command='getall StaticMeshComponent '+field+' OUTER='+path
            query=probe._read_command(client,log,command,re.compile(r'\.'+field+r' = '),5.)
            rows=list(_lines(query['log']))
            assert len(rows)==1 and rows[0][0]=='StaticMeshComponent' and rows[0][1]==path+'.LookAtGlyph' and rows[0][2]==field
            values[field]=_body_instance(rows[0][3]) if field=='BodyInstance' else rows[0][3]
            queries.append(query)
        facts[name]=values
    after=probe.service_health(ROOT);probe._require_owner(marker,job,owner)
    assert scene==probe.scene_process(ROOT)
    assert all(before[n]['instanceId']==after[n]['instanceId'] for n in before)
    body_after=_body(client)
    assert compare_poses(body_before,body_after,.01,.2)['matches']
    result=dict(sourceEnvelope=reference,sceneProcessIdentity=scene,queries=queries,facts=facts,
        bodyBefore=body_before,bodyAfter=body_after,controlApplied=False,
        acceptedAsCompletionEvidence=False,executionEligible=False,
        scope='readonly_camera_glyph_runtime_properties_supplement')
    probe._json(folder/'camera_glyph_review.json',result)
    marker.unlink()
    print(json.dumps(dict(facts=facts,consoleRequests=len(queries)),ensure_ascii=True))
