"""Read-only worker/artifact reconciliation. Never adopts orphan frames as evidence."""
import hashlib
import json
from pathlib import Path

from .data_lock import lock_available
from .process_identity import generation_alive
from .configuration import VERSION_KEYS


def worker_exit_reasons(store,record):
    lifecycle=record.get('captureLifecycle',{})
    if lifecycle.get('protocolVersion')!='1.0':
        return ['legacy_worker_exit_not_proven']
    lock=store.root/'missions'/record['id']/'capture.lock'
    if lifecycle.get('lockPath') and Path(lifecycle['lockPath']).resolve()!=lock.resolve():
        return ['capture_lock_identity_mismatch']
    identity=lifecycle.get('processIdentity')
    if identity:
        try:
            if generation_alive(identity):
                return ['capture_worker_alive']
        except (OSError,ValueError,KeyError):
            return ['capture_worker_identity_unavailable']
    elif lifecycle.get('state') not in ('not_started','preparing','exited'):
        return ['capture_worker_identity_missing']
    try:
        if not lock_available(lock):
            return ['capture_lock_still_owned']
    except OSError:
        return ['capture_lock_unavailable']
    return []


def artifact_snapshot(store,record):
    folder=(store.root/'missions'/record['id']/'observations').resolve()
    total,complete=0,0
    issues=[]
    fatal=[]
    request_ids={e['payload'].get('requestId') for e in store.events(record['id'])
                 if e['eventType']=='capture_requested' and e['payload'].get('requestId')}
    if not folder.exists():
        return dict(bytes=0,complete=0,issues=[],fatal=[],requestIds=sorted(request_ids))
    for directory in sorted(folder.iterdir()):
        if not directory.is_dir():
            continue
        try:
            directory.resolve().relative_to(folder)
        except ValueError:
            fatal.append('observation_directory_outside_run:'+directory.name)
            continue
        files={}
        for name in ('rgb.png','depth_planar.npy','metadata.json'):
            file=directory/name
            if not file.exists():
                continue
            try:
                file.resolve().relative_to(folder)
            except ValueError:
                fatal.append('artifact_outside_run:'+directory.name+'/'+name)
                continue
            total+=file.stat().st_size
            files[name]=file
        metadata=files.get('metadata.json')
        if metadata is None:
            issues.append('partial_observation:'+directory.name)
            continue
        try:
            packet=json.loads(metadata.read_text(encoding='utf-8'))
            if (packet.get('missionId')!=record['id'] or packet.get('runId')!=record['runId'] or
                packet.get('observationId')!=directory.name):
                fatal.append('metadata_identity_mismatch:'+directory.name)
                continue
            if packet.get('captureRequestId') not in request_ids:
                fatal.append('metadata_request_not_registered:'+directory.name)
                continue
            if any(packet.get(key)!=record['contract'].get(key) for key in VERSION_KEYS):
                fatal.append('metadata_configuration_mismatch:'+directory.name)
                continue
            k=packet.get('intrinsics',{})
            if not isinstance(k,dict) or type(k.get('width')) is not int or type(k.get('height')) is not int or min(k['width'],k['height'])<=0:
                raise ValueError('incomplete_intrinsics')
            rgb=files.get('rgb.png')
            if rgb and Path(packet.get('imageRef','')).resolve()!=rgb.resolve():
                fatal.append('rgb_reference_mismatch:'+directory.name)
                continue
            if not rgb or hashlib.sha256(rgb.read_bytes()).hexdigest()!=packet.get('sha256'):
                raise ValueError('rgb_integrity')
            if packet.get('depthRef'):
                depth=files.get('depth_planar.npy')
                if depth and Path(packet['depthRef']).resolve()!=depth.resolve():
                    fatal.append('depth_reference_mismatch:'+directory.name)
                    continue
                if not depth or hashlib.sha256(depth.read_bytes()).hexdigest()!=packet.get('depthSha256'):
                    raise ValueError('depth_integrity')
            complete+=1
        except (ValueError,TypeError,AttributeError,UnicodeError):
            issues.append('incomplete_or_corrupt_observation:'+directory.name)
    return dict(bytes=total,complete=complete,issues=issues,fatal=fatal,requestIds=sorted(request_ids))


def reconcile(store,mid,elapsed_seconds=None,blocking_reasons=()):
    record=store.get(mid)
    reasons=list(blocking_reasons)+worker_exit_reasons(store,record)
    snapshot=None
    usage=None
    if not reasons:
        try:
            snapshot=artifact_snapshot(store,record)
            reasons=snapshot['fatal']
        except OSError:
            reasons=['capture_artifacts_unavailable']
    recovery=dict(state='blocked' if reasons else 'reconciled',reasons=reasons,
                  workerId=record.get('captureLifecycle',{}).get('workerId'),
                  evidenceAdopted=False,scope='observation_rgb_depth_metadata_only')
    events=store.events(mid)
    settled={e['payload'].get('requestId') for e in events if e['eventType'] in ('capture_finished','capture_failed')}
    if snapshot:
        recovery.update(observedArtifactBytes=snapshot['bytes'],completeArtifacts=snapshot['complete'],
                        artifactIssues=snapshot['issues'],registeredRequestIds=snapshot['requestIds'])
        recovery['unansweredRequestIds']=[rid for rid in snapshot['requestIds'] if rid not in settled]
    if not reasons and record.get('usageSchemaVersion')=='1.0':
        usage=dict(record['usage'])
        usage['artifactBytes']=max(usage['artifactBytes'],snapshot['bytes'])
        usage['sensorFrameRequests']=max(usage['sensorFrameRequests'],len(snapshot['requestIds']))
        usage['sensorFramesPersisted']=max(usage['sensorFramesPersisted'],snapshot['complete'])
        usage['discardedObservations']=max(usage['discardedObservations'],
            usage['sensorFramesPersisted']-usage['acceptedObservations'])
        if elapsed_seconds is not None:
            usage['elapsedSeconds']=max(usage.get('elapsedSeconds',0),elapsed_seconds)
    fingerprint=dict(recovery,usage=usage)
    recovery['fingerprint']=hashlib.sha256(json.dumps(fingerprint,sort_keys=True).encode()).hexdigest()
    return store.settle_capture(mid,recovery,usage,release=not reasons)
