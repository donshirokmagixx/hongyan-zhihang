"""Prepare and publish a ground-only collision attribution transaction."""
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import uuid

from .camera_geometry import compare_poses
from .environment_probe import scene_process
from .liftoff_probe import evidence_root
from .maintenance import active as maintenance_active
from .store import Conflict
from .vehicle_envelope_probe import _json
from .vertical_preflight import load_liftoff_evidence
from .voxel_geometry import decode_binvox
from .attribution_geometry import analyze_attribution


def start(executor,workspace,payload):
    if payload!={}:raise ValueError('Collision attribution accepts no state or command overrides')
    workspace=Path(workspace).resolve()
    with executor.lock:
        if ((executor.store.root/'motion_capture_unresolved.json').exists() or
            (executor.store.root/'observation_task_dispatch_unresolved.json').exists() or
            executor.current or executor.store.active() or executor.store.active_diagnostic() or
            executor.store.active_camera_job() or executor.quarantined or not executor.connected or
            executor.vertical_preflight_inflight or executor.vertical_context.pending or
            executor.collision_prepare_pending or executor.collision_probe.status()['active'] or
            executor.trial_preparing or executor.vertical_trial.status()['active'] or
            executor.stop_event.is_set() or maintenance_active(workspace)):
            raise Conflict('Executor is busy, unresolved or unavailable')
        executor.collision_prepare_pending=True
    try:
        ref=json.loads((evidence_root(workspace)/'latest.json').read_text(encoding='utf-8'))
        source=load_liftoff_evidence(workspace,ref['id'],ref['artifactSha256'])
        scene=scene_process(workspace)
        if scene!=source['dossier']['sceneProcessIdentity']:raise Conflict('Source grid belongs to another scene process')
        identifier='collision-'+uuid.uuid4().hex
        folder=executor.store.root/'collision_probes'/identifier;folder.mkdir(parents=True,exist_ok=False)
        spec=dict(jobId=identifier,sceneProcessIdentity=scene,actorPath=source['sourceEnvelope']['actorPath'],
            request=copy.deepcopy(source['dossier']['probe']['request']),outputFolder=str(folder.resolve()),
            originalPause=False,originalCollision=True)
        with executor.lock:
            t=executor.telemetry
            body=dict(pose=t['position'],orientation=t['orientation']) if t else None
            if (not t or not t['landed'] or t['apiControl'] or t['speed']>.05 or
                not compare_poses(body,source['dossier']['probe']['bodyAfter'],.01,.2)['matches'] or
                executor.current or executor.store.active_camera_job() or maintenance_active(workspace)):
                raise Conflict('Current vehicle does not match the grounded source reference')
            _json(folder/'submission.json',dict(sourceEvidence=ref,bodyPose=body,sourceEnvelope=source['dossier']['sourceEnvelope'],
                executorInstance=executor.session,sceneProcessIdentity=scene,simulationStateApplied=True,
                flightControlApplied=False,executionEligible=False))
            return executor.collision_probe.begin(spec)
    finally:
        with executor.lock:executor.collision_prepare_pending=False


def report(store,job_id):
    import re
    if not isinstance(job_id,str) or not re.fullmatch(r'collision-[a-f0-9]{32}',job_id):raise ValueError('Invalid collision job identity')
    folder=(store.root/'collision_probes'/job_id).resolve()
    folder.relative_to((store.root/'collision_probes').resolve())
    state=json.loads((folder/'state.json').read_text(encoding='utf-8'))
    if state['jobId']!=job_id:raise ValueError('Collision state identity mismatch')
    if state['state']!='succeeded' or state.get('restorationVerified') is not True:
        return dict(job=state,evidence=None,flightControlApplied=False)
    target=folder/'dossier.json'
    if target.exists():
        return dict(job=state,evidence=json.loads(target.read_text(encoding='utf-8')),
            artifactSha256=hashlib.sha256(target.read_bytes()).hexdigest())
    grids=[];artifacts=[]
    events=[json.loads(line) for line in (folder/'journal.jsonl').read_text(encoding='utf-8').splitlines()]
    captures=[event['receipt'] for event in events if event.get('event')=='returned' and event.get('operation')=='capture_voxel']
    if len(captures)!=3:raise ValueError('Missing capture receipts')
    for name,receipt in zip(('A1.binvox','B.binvox','A2.binvox'),captures):
        path=folder/name;raw=path.read_bytes()
        if len(raw)!=receipt.get('bytes') or hashlib.sha256(raw).hexdigest()!=receipt.get('sha256'):
            raise ValueError('Collision capture changed after its worker receipt')
        grids.append(decode_binvox(raw,state['spec']['request']))
        artifacts.append(dict(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
    analysis=analyze_attribution(*grids,state['origin'])
    for name in ('state.json','journal.jsonl','submission.json'):
        raw=(folder/name).read_bytes();artifacts.append(dict(file=name,bytes=len(raw),sha256=hashlib.sha256(raw).hexdigest()))
    dossier=dict(schemaVersion='1.0',id=job_id,recordedAt=datetime.now(timezone.utc).isoformat(),
        scope='restored_paused_actor_collision_attribution',job=state,
        submission=json.loads((folder/'submission.json').read_text(encoding='utf-8')),
        analysis=analysis,artifacts=artifacts,simulationStateApplied=True,controlApplied=True,
        flightControlApplied=False,executionEligible=False,acceptedAsCompletionEvidence=False)
    artifact=_json(target,dossier)
    return dict(job=state,evidence=dossier,artifactSha256=artifact['sha256'])
