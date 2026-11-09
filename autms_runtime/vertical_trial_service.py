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
from .dispatch import StartNotDispatched
from .vertical_trial import make_validated_grant

OBSERVATION_MIN_REMAINING_SECONDS=45.


def require_observation_validity(profile,age):
    """Reserve time for the fixed ascent/return; never extend source validity."""
    if profile['validitySeconds']-age<OBSERVATION_MIN_REMAINING_SECONDS:
        raise StartNotDispatched('Checkpoint observation needs at least 45 seconds of source validity remaining; prepare a fresh admission')


def _fresh(profile):
    stamp=datetime.fromisoformat(profile['observedAt'])
    if stamp.tzinfo is None:raise ValueError('Admission observation needs an explicit timezone')
    age=(datetime.now(timezone.utc)-stamp).total_seconds()
    if not 0<=age<=min(profile['validitySeconds'],60):raise StartNotDispatched('Admission observation expired; collect a fresh collision attribution')
    return age


def start_horizontal(executor,workspace,payload):
    """Resolve an immutable geometry reference; HTTP never supplies a route."""
    required={'profileId','artifactSha256','expectedExecutorInstance','ownerInstance'}
    if not isinstance(payload,dict) or set(payload)!=required:
        raise ValueError('Expected exact horizontal profile reference and runtime owner')
    reference=dict(id=payload['profileId'],artifactSha256=payload['artifactSha256'])
    return start(executor,workspace,payload,horizontal_reference=reference)


def start_horizontal_observation(executor,workspace,payload):
    """Opt in to one dwell window; this does not change the physical route."""
    required={'profileId','artifactSha256','expectedExecutorInstance','ownerInstance'}
    if not isinstance(payload,dict) or set(payload)!=required:
        raise ValueError('Expected exact horizontal profile reference and runtime owner')
    reference=dict(id=payload['profileId'],artifactSha256=payload['artifactSha256'])
    return start(executor,workspace,payload,horizontal_reference=reference,observation_enabled=True)


def start(executor,workspace,payload,*,horizontal_reference=None,observation_enabled=False):
    if type(observation_enabled) is not bool or observation_enabled and horizontal_reference is None:
        raise ValueError('Observation mode requires horizontal geometry')
    required={'profileId','artifactSha256','expectedExecutorInstance','ownerInstance'}
    if not isinstance(payload,dict) or set(payload)!=required:raise ValueError('Expected exact admission reference and runtime owner')
    if not isinstance(payload['ownerInstance'],str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',payload['ownerInstance']):
        raise ValueError('Invalid runtime owner')
    workspace=Path(workspace).resolve()
    with executor.lock:
        if any((executor.store.root/name).exists() for name in (
            'execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','vertical_trial_unresolved.json','motion_capture_unresolved.json','observation_task_dispatch_unresolved.json')):
            raise StartNotDispatched('Unresolved execution ownership marker blocks a new vertical trial')
        if (executor.stop_event.is_set() or executor.current or executor.store.active() or
            executor.store.active_diagnostic() or executor.store.active_camera_job() or executor.quarantined or executor.camera.status().get('cameraQuarantined') or
            executor.vertical_preflight_inflight or executor.vertical_context.pending or executor.trial_preparing or
            executor.vertical_trial.status()['active'] or executor.collision_prepare_pending or
            executor.collision_probe.status()['active'] or not executor.connected or maintenance_active(workspace)):
            raise StartNotDispatched('Executor is busy, unresolved or unavailable')
        if payload['expectedExecutorInstance']!=executor.session:raise StartNotDispatched('Executor instance changed')
        executor.trial_preparing=True
    dispatch_started=False
    try:
        horizontal_plan=None
        if horizontal_reference is not None:
            from .horizontal_admission import load_profile as load_horizontal
            horizontal=load_horizontal(workspace,horizontal_reference['id'],horizontal_reference['artifactSha256'])
            horizontal_plan=(horizontal,horizontal_reference)
            source=horizontal['sourceBaseAdmission']
            payload=dict(payload,profileId=source['id'],artifactSha256=source['artifactSha256'])
        profile=load_profile(workspace,payload['profileId'],payload['artifactSha256'])
        age=_fresh(profile)
        if observation_enabled:require_observation_validity(profile,age)
        scene=scene_process(workspace)
        if scene!=profile['sceneProcessIdentity']:raise Conflict('Admission belongs to another scene generation')
        if horizontal_plan is not None:
            horizontal, horizontal_reference=horizontal_plan
            # This path is server-only and still checks the independently loaded base.
            if (horizontal['sourceBaseAdmission']!=dict(id=payload['profileId'],artifactSha256=payload['artifactSha256']) or
                any(horizontal[key]!=profile[key] for key in
                    ('sceneProcessIdentity','settingsSha256','observedAt','validitySeconds','origin','homeFrame'))):
                raise Conflict('Horizontal geometry and base admission differ')
            _fresh(horizontal)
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
            if observation_enabled:require_observation_validity(profile,age)
            if (not 0<=executor.clock()-refreshed['refreshedMonotonic']<=.5 or executor.stop_event.is_set() or
                not executor.connected or executor.quarantined or executor.current or executor.store.active() or
                executor.store.active_diagnostic() or executor.store.active_camera_job() or executor.camera.status().get('cameraQuarantined') or
                executor.vertical_trial.status()['active'] or executor.collision_probe.status()['active'] or maintenance_active(workspace)):
                raise Conflict('Live admission context became unavailable')
            identifier='vertical-'+uuid.uuid4().hex
            reference=dict(id=payload['profileId'],artifactSha256=payload['artifactSha256'])
            plan=dict(profile=reference,scene=scene,origin=t['position'])
            if horizontal_plan is not None:plan['horizontalProfile']=horizontal_reference
            if observation_enabled:plan['captureMode']='checkpoint_rgbd_once'
            binding=dict(executorInstance=executor.session,runId=identifier,commandId='command-'+uuid.uuid4().hex,
                planSha256=hashlib.sha256(json.dumps(plan,sort_keys=True).encode()).hexdigest(),
                sceneGeneration=scene)
            grant=make_validated_grant(binding,t['position'],profile['verticalGuardLimits'],reference,profile['settingsSha256'])
            # From this point a file/worker failure may have accepted a real run.
            dispatch_started=True
            if horizontal_plan is None:state=executor.vertical_trial.begin(grant,t)
            else:
                from .vertical_trial import make_horizontal_authorization
                authorization=make_horizontal_authorization(horizontal,horizontal_reference,
                    executor.clock()+max(0.,profile['validitySeconds']-age))
                if observation_enabled:
                    state=executor.vertical_trial.begin(grant,t,horizontal_authorization=authorization,observation_enabled=True)
                else:state=executor.vertical_trial.begin(grant,t,horizontal_authorization=authorization)
            executor.wake_event.set()  # Leave idle polling before the 0.5s first-sample deadline.
            executor.trial_admission_deadline=executor.clock()+max(0.,profile['validitySeconds']-age)
            token=secrets.token_hex(24)
            executor.trial_credential=dict(runId=identifier,ownerInstance=payload['ownerInstance'],token=token)
            result=dict(runId=identifier,token=token,ownerInstance=payload['ownerInstance'],
                executorInstance=executor.session,ttlSeconds=3.,state=state['state'],profileAgeSeconds=age)
            if horizontal_plan is not None:result['scope']=horizontal['scope']
            if observation_enabled:result['captureMode']='checkpoint_rgbd_once'
            return result
    except (PreflightConflict,PreflightUnavailable,PreflightTimeout) as error:
        raise StartNotDispatched('Live trial context unavailable: '+str(error)) from None
    except (Conflict,ValueError,TypeError,KeyError,OSError) as error:
        if not dispatch_started:
            raise StartNotDispatched(str(error)) from None
        raise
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
    scope='native_horizontal_out_and_back_trial_only' if state.get('horizontalAuthorization') else 'native_vertical_trial_only'
    return dict(trial=state,events=[json.loads(line) for line in events.splitlines() if line],
        missionSuccess='unknown',acceptedAsCompletionEvidence=False,scope=scope)


def recover_ground(executor,workspace,payload):
    """Validate archived contact off the control thread, then queue a fresh watch."""
    if not isinstance(payload,dict) or set(payload)!={'runId','expectedExecutorInstance'}:
        raise ValueError('Ground recovery accepts only run and current executor identities')
    workspace=Path(workspace).resolve()
    with executor.lock:
        status=executor.vertical_trial.status()
        if (payload['expectedExecutorInstance']!=executor.session or not status['quarantined'] or
            status['runId']!=payload['runId'] or executor.trial_preparing or executor.trial_ground_recovery_proof is not None or
            executor.stop_event.is_set() or not executor.connected or executor.current or executor.store.active() or
            executor.store.active_diagnostic() or executor.store.active_camera_job() or executor.camera.status().get('cameraQuarantined') or
            executor.collision_probe.status()['active'] or maintenance_active(workspace)):
            raise Conflict('Ground recovery requires this quarantined run and an available sole executor')
        if any((executor.store.root/name).exists() for name in ('execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json')):
            raise Conflict('Other unresolved ownership blocks vertical ground recovery')
        executor.trial_preparing=True
    try:
        from .ground_recovery import build_ground_recovery_proof
        scene=scene_process(workspace)
        proof=build_ground_recovery_proof(executor.store,payload['runId'],executor.session,scene)
        with executor.lock:
            status=executor.vertical_trial.status()
            if (not status['quarantined'] or status['runId']!=payload['runId'] or executor.stop_event.is_set() or
                not executor.connected or maintenance_active(workspace)):
                raise Conflict('Ground recovery context changed during archive verification')
            executor.trial_ground_recovery_proof=proof
            executor.wake_event.set()
            return dict(runId=payload['runId'],state='pending_fresh_ground_recovery',controlApplied=False,
                scope='ground_stop_disarm_release_only',motionReplayAllowed=False)
    finally:
        with executor.lock:executor.trial_preparing=False
