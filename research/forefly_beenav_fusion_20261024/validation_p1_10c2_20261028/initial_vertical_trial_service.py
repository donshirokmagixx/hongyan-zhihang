"""Trusted admission and private runtime lease for one native vertical trial."""
import copy
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import secrets
import uuid

from .base_admission import load_profile
from .camera_geometry import compare_poses
from .environment_probe import scene_process
from .maintenance import active as maintenance_active
from .preflight_context import PreflightConflict,PreflightUnavailable,PreflightTimeout
from .store import Conflict
from .vertical_trial import make_validated_grant


def _fresh(profile):
    stamp=datetime.fromisoformat(profile['observedAt'])
    if stamp.tzinfo is None:raise ValueError('Admission observation needs an explicit timezone')
    age=(datetime.now(timezone.utc)-stamp).total_seconds()
    if not 0<=age<=min(profile['validitySeconds'],60):raise Conflict('Admission observation expired; collect a fresh collision attribution')
    return age


def start(executor,workspace,payload):
    required={'profileId','artifactSha256','expectedExecutorInstance','ownerInstance'}
    if not isinstance(payload,dict) or set(payload)!=required:raise ValueError('Expected exact admission reference and runtime owner')
    if not isinstance(payload['ownerInstance'],str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',payload['ownerInstance']):
        raise ValueError('Invalid runtime owner')
    workspace=Path(workspace).resolve()
    with executor.lock:
        if any((executor.store.root/name).exists() for name in (
            'execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','vertical_trial_unresolved.json')):
            raise Conflict('Unresolved execution ownership marker blocks a new vertical trial')
        if (executor.stop_event.is_set() or executor.current or executor.store.active() or
            executor.store.active_diagnostic() or executor.store.active_camera_job() or executor.quarantined or executor.camera.status().get('cameraQuarantined') or
            executor.vertical_preflight_inflight or executor.vertical_context.pending or executor.trial_preparing or
            executor.vertical_trial.status()['active'] or executor.collision_prepare_pending or
            executor.collision_probe.status()['active'] or not executor.connected or maintenance_active(workspace)):
            raise Conflict('Executor is busy, unresolved or unavailable')
        if payload['expectedExecutorInstance']!=executor.session:raise Conflict('Executor instance changed')
        executor.trial_preparing=True
    try:
        profile=load_profile(workspace,payload['profileId'],payload['artifactSha256'])
        age=_fresh(profile);scene=scene_process(workspace)
        if scene!=profile['sceneProcessIdentity']:raise Conflict('Admission belongs to another scene generation')
        with executor.lock:baseline_stamp=executor.maximum_sensor_stamp
        refreshed=executor.vertical_context.request(timeoutSeconds=4.)
        snapshot=refreshed['snapshot'];t=snapshot['telemetry']
        if (refreshed['executorInstance']!=executor.session or
            baseline_stamp is not None and int(t['sensorTimestampNs'])<baseline_stamp):
            raise Conflict('Refreshed trial context belongs to another executor or predates its cache')
        if (snapshot['settingsSha256']!=profile['settingsSha256'] or t.get('simulatorPaused') is not False or
            not compare_poses(dict(pose=t['position'],orientation=t['orientation']),profile['homeFrame']['bodyPose'],.02,.5)['matches']):
            raise Conflict('Current scene settings, pause or home pose differ from admission')
        with executor.lock:
            age=_fresh(profile)
            if (not 0<=executor.clock()-refreshed['refreshedMonotonic']<=.5 or executor.stop_event.is_set() or
                not executor.connected or executor.quarantined or executor.current or executor.store.active() or
                executor.store.active_diagnostic() or executor.store.active_camera_job() or executor.camera.status().get('cameraQuarantined') or
                executor.vertical_trial.status()['active'] or executor.collision_probe.status()['active'] or maintenance_active(workspace)):
                raise Conflict('Live admission context became unavailable')
            identifier='vertical-'+uuid.uuid4().hex
            reference=dict(id=payload['profileId'],artifactSha256=payload['artifactSha256'])
            binding=dict(executorInstance=executor.session,runId=identifier,commandId='command-'+uuid.uuid4().hex,
                planSha256=hashlib.sha256(json.dumps(dict(profile=reference,scene=scene,origin=t['position']),sort_keys=True).encode()).hexdigest(),
                sceneGeneration=scene)
            grant=make_validated_grant(binding,t['position'],profile['verticalGuardLimits'],reference,profile['settingsSha256'])
            state=executor.vertical_trial.begin(grant,t)
            executor.trial_admission_deadline=executor.clock()+max(0.,profile['validitySeconds']-age)
            token=secrets.token_hex(24)
            executor.trial_credential=dict(runId=identifier,ownerInstance=payload['ownerInstance'],token=token)
            return dict(runId=identifier,token=token,ownerInstance=payload['ownerInstance'],
                executorInstance=executor.session,ttlSeconds=3.,state=state['state'],profileAgeSeconds=age)
    except (PreflightConflict,PreflightUnavailable,PreflightTimeout) as error:
        raise Conflict('Live trial context unavailable: '+str(error)) from None
    finally:
        with executor.lock:executor.trial_preparing=False


def command(executor,action,payload):
    if set(payload)!={'runId','token','ownerInstance'}:raise ValueError('Expected private trial credential')
    with executor.lock:
        secret=executor.trial_credential
        if (not secret or any(payload[k]!=secret[k] for k in ('runId','ownerInstance')) or
            not secrets.compare_digest(str(payload['token']),secret['token'])):raise Conflict('Wrong trial control owner')
        status=executor.vertical_trial.status()
        if not status['active']:return dict(active=False,runId=status['runId'],state=status['state'])
        binding=executor.vertical_trial.current['grant']['binding']
        if action=='heartbeat':executor.vertical_trial.heartbeat(binding)
        elif action=='abort':executor.vertical_trial.abort(binding)
        else:raise ValueError('Unknown vertical trial command')
        return dict(active=True,runId=status['runId'],state=executor.vertical_trial.status()['state'])


def report(store,run_id):
    if not isinstance(run_id,str) or not re.fullmatch(r'vertical-[a-f0-9]{32}',run_id):raise ValueError('Invalid trial ID')
    root=(store.root/'vertical_trials').resolve();folder=(root/run_id).resolve();folder.relative_to(root)
    state=json.loads((folder/'state.json').read_text(encoding='utf-8'))
    if state.get('runId')!=run_id:raise ValueError('Trial report identity mismatch')
    events=(folder/'events.jsonl').read_text(encoding='utf-8')
    return dict(trial=state,events=[json.loads(line) for line in events.splitlines() if line],
        missionSuccess='unknown',acceptedAsCompletionEvidence=False,scope='native_vertical_trial_only')
