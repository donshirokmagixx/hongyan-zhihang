"""Read-only preflight of immutable vertical diagnostics and trusted live state.

Call this from an HTTP/background worker, never the control tick. No adapter,
RPC, process discovery, clock read, lease, arm/takeoff or motion call exists here.
Caller-supplied HTTP state is not a substitute for executor_context.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

from .camera_geometry import compare_poses,normalize_pose
from .liftoff_policy import analyze_liftoff,compute_grid_digest
from .liftoff_probe import evidence_root,SCOPE
from .regions import load_region,region_digest
from .vehicle_envelope_probe import evidence_root as envelope_root
from .voxel_geometry import decode_binvox

_SHA=re.compile(r'^[a-f0-9]{64}$')
_MAX_FILE=8*1024*1024
_LIFTOFF_FILES={'analysis.json','contact_comparison.json','candidate_envelope.json','policy_request.json',
    'scene/settings.json','scene/registration.json','scene/voxel_request.json',
    'scene/collision.binvox','scene/body_samples.json'}
_ENVELOPE_FILES={'queries.json','components.json','assets.json','envelope.json',
    'settings.json','child_inventory.json','candidate_profile.json'}
_REQUEST_FIELDS={'evidenceId','artifactSha256','riseMeters','expectedExecutorInstance','commandId'}
MAX_OBSERVATION_AGE_SECONDS=5.
MAX_CACHE_AGE_SECONDS=1.


def _finite(value,maximum=1000000):
    if type(value) not in (int,float):return False
    try:return math.isfinite(value) and abs(value)<=maximum
    except OverflowError:return False


def _sha(value):return isinstance(value,str) and _SHA.fullmatch(value) is not None


def _json(raw):
    def reject(value):raise ValueError('Nonfinite JSON value: '+value)
    return json.loads(raw,parse_constant=reject)


def _read(path,root):
    declared=Path(path);resolved=declared.resolve();resolved.relative_to(root)
    before=resolved.stat()
    if not resolved.is_file() or not 0<before.st_size<=_MAX_FILE:
        raise ValueError('Missing or oversized preflight evidence')
    content=resolved.read_bytes();after=resolved.stat()
    signature=lambda value:(value.st_dev,value.st_ino,value.st_size,value.st_mtime_ns)
    if signature(before)!=signature(after) or declared.resolve()!=resolved or len(content)!=before.st_size:
        raise ValueError('Evidence changed while being verified')
    return content


def _same(left,right):
    # Input SHA-256 is exact. Only derived geometry may differ by one ULP
    # between native Python 3.8 math.hypot and the 3.11 HTTP worker.
    if type(left) is float and type(right) is float:
        return math.isfinite(left) and math.isfinite(right) and math.isclose(left,right,rel_tol=1e-12,abs_tol=1e-12)
    if isinstance(left,dict) and isinstance(right,dict):
        return left.keys()==right.keys() and all(_same(left[key],right[key]) for key in left)
    if isinstance(left,list) and isinstance(right,list):
        return len(left)==len(right) and all(_same(a,b) for a,b in zip(left,right))
    return type(left)==type(right) and left==right


def _archive(workspace,root,identifier,sha,pattern,scope,required):
    if not isinstance(identifier,str) or not re.fullmatch(pattern,identifier) or not _sha(sha):
        raise ValueError('Invalid immutable preflight evidence reference')
    root=root.resolve();root.relative_to(workspace)
    folder=(root/identifier).resolve();folder.relative_to(root)
    raw=_read(folder/'dossier.json',folder)
    if hashlib.sha256(raw).hexdigest()!=sha:raise ValueError('Preflight dossier hash mismatch')
    dossier=_json(raw)
    if (not isinstance(dossier,dict) or dossier.get('schemaVersion')!='1.0' or dossier.get('id')!=identifier or
        dossier.get('scope')!=scope or any(dossier.get(key) is not False for key in
            ('executionEligible','acceptedAsCompletionEvidence','controlApplied'))):
        raise ValueError('Preflight evidence identity, schema or shadow permission scope mismatch')
    records=dossier.get('artifacts')
    if not isinstance(records,list) or not 1<=len(records)<=16:raise ValueError('Unbounded preflight artifacts')
    artifacts={}
    for item in records:
        if not isinstance(item,dict):raise ValueError('Invalid preflight artifact')
        name=item.get('file')
        if name not in required or name in artifacts or not _sha(item.get('sha256')) or type(item.get('bytes')) is not int:
            raise ValueError('Unsafe, duplicate or unsupported preflight artifact')
        content=_read(folder/name,folder)
        if len(content)!=item['bytes'] or hashlib.sha256(content).hexdigest()!=item['sha256']:
            raise ValueError('Preflight source artifact hash mismatch')
        value=content if name.endswith('.binvox') else _json(content)
        if not name.endswith('.binvox') and not isinstance(value,dict):
            raise ValueError('Expected structured JSON preflight artifact')
        artifacts[name]=value
    if set(artifacts)!=required:raise ValueError('Incomplete preflight evidence artifact set')
    return dossier,artifacts


def load_liftoff_evidence(workspace,evidence_id,artifact_sha256):
    """Verify the exact referenced archive, not the mutable latest pointer."""
    workspace=Path(workspace).resolve()
    dossier,artifacts=_archive(workspace,evidence_root(workspace),evidence_id,artifact_sha256,
        r'liftoff-[a-f0-9]{32}',SCOPE,_LIFTOFF_FILES)
    source=dossier.get('sourceEnvelope')
    if not isinstance(source,dict) or source.get('scope')!='vehicle_component_envelope_diagnostic_only' or source.get('executionEligible') is not False:
        raise ValueError('Invalid preflight envelope reference')
    envelope,envelope_artifacts=_archive(workspace,envelope_root(workspace),source.get('id'),source.get('artifactSha256'),
        r'envelope-[a-f0-9]{32}','vehicle_component_envelope_diagnostic_only',_ENVELOPE_FILES)
    if source.get('recordedAt')!=envelope.get('recordedAt'):
        raise ValueError('Source envelope timestamp binding changed')
    candidate=envelope_artifacts['candidate_profile.json']
    if (not isinstance(candidate,dict) or candidate.get('sourceEnvelopeId')!=source['id'] or
        candidate.get('executionEligible') is not False or candidate.get('acceptedAsCompletionEvidence') is not False or
        not _finite(candidate.get('bodyRadiusMeters'),2) or candidate['bodyRadiusMeters']<=0):
        raise ValueError('Invalid preflight envelope candidate scope')
    if (_scene(dossier.get('sceneProcessIdentity')) is None or dossier.get('sceneProcessIdentity')!=envelope.get('sceneProcessIdentity') or
        dossier.get('sourceEnvelopeRecordedAt')!=envelope.get('recordedAt')):
        raise ValueError('Preflight envelope scene association changed')
    geometry=dossier.get('envelope')
    if not isinstance(geometry,dict) or geometry.get('bodyRadiusMeters')!=candidate['bodyRadiusMeters']:
        raise ValueError('Vertical geometry does not use the bound envelope candidate')
    bound=artifacts['candidate_envelope.json']
    if (not isinstance(bound,dict) or bound.get('sourceEnvelope')!=source or bound.get('envelope')!=geometry or
        bound.get('registeredRegionDigest')!=dossier.get('regionDigest') or bound.get('registeredRegionModified') is not False):
        raise ValueError('Preflight candidate geometry provenance changed')
    region=load_region(workspace,'city_spawn_low_candidate_v1')
    if region_digest(region)!=dossier.get('regionDigest'):raise ValueError('Registered region changed since the vertical diagnostic')
    assets=envelope_artifacts['assets.json'].get('sourceFiles')
    if not isinstance(assets,list) or not 1<=len(assets)<=8:raise ValueError('Unbounded preflight envelope asset inputs')
    seen=set()
    for item in assets:
        name=item.get('relativePath') if isinstance(item,dict) else None
        if not isinstance(name,str) or name in seen or not _sha(item.get('sha256')):
            raise ValueError('Invalid or duplicate envelope asset reference')
        seen.add(name);raw=_read(workspace/name,workspace)
        if hashlib.sha256(raw).hexdigest()!=item['sha256']:raise ValueError('Envelope input asset changed')
    probe=dossier.get('probe')
    if not isinstance(probe,dict):raise ValueError('Missing frozen vertical scene probe')
    request=artifacts['scene/voxel_request.json']
    if not _same(request,probe.get('request')):raise ValueError('Frozen voxel request differs from the dossier')
    if not _same(artifacts['scene/registration.json'],probe.get('registration')):
        raise ValueError('Frozen frame registration differs from the dossier')
    samples=artifacts['scene/body_samples.json']
    if (not isinstance(samples,dict) or not _same(samples.get('before'),probe.get('bodyBefore')) or
        not _same(samples.get('after'),probe.get('bodyAfter'))):
        raise ValueError('Frozen body samples differ from the dossier')
    raw_grid=artifacts['scene/collision.binvox']
    if hashlib.sha256(raw_grid).hexdigest()!=dossier.get('gridSha256'):
        raise ValueError('Frozen voxel payload is not bound to the dossier')
    settings=probe.get('settingsSha256')
    settings_record=next(v for v in dossier['artifacts'] if v['file']=='scene/settings.json')
    settings_folder=(evidence_root(workspace)/evidence_id).resolve()
    raw_settings=_read(settings_folder/'scene/settings.json',settings_folder)
    file_hash=hashlib.sha256(raw_settings).hexdigest()
    # Historical probes used Path.write_text, expanding every SDK LF to CRLF on
    # Windows (including CRLF -> CRCRLF). Preserve their byte hash and verify the
    # single inverse text-mode conversion, never arbitrary JSON formatting.
    # This preserves their immutable byte hash and verifies this one exact
    # reversible representation; semantic JSON equality alone is insufficient.
    sdk_hashes={file_hash}
    sdk_hashes.add(hashlib.sha256(raw_settings.replace(b'\r\n',b'\n')).hexdigest())
    if (not _sha(settings) or file_hash!=settings_record['sha256'] or settings not in sdk_hashes or settings!=envelope.get('settingsSha256') or
        artifacts['scene/settings.json']!=envelope_artifacts['settings.json']):
        raise ValueError('Effective settings differ across the evidence chain')
    grid=decode_binvox(raw_grid,request)
    policy_request=artifacts['policy_request.json']
    facts=policy_request.get('facts')
    if (not isinstance(facts,dict) or facts.get('configurationSha256')!=settings or
        facts.get('sceneGeneration')!=dossier['sceneProcessIdentity'] or
        facts.get('gridSceneGeneration')!=dossier['sceneProcessIdentity'] or
        facts.get('envelopeSceneGeneration')!=envelope['sceneProcessIdentity']):
        raise ValueError('Frozen policy inputs do not bind the effective settings')
    analysis=analyze_liftoff(grid,probe['bodyAfter']['pose'],geometry,policy_request)
    if (not _same(analysis,dossier.get('analysis')) or not _same(analysis,artifacts['analysis.json']) or
        analysis['gridDigest']!=compute_grid_digest(grid)):
        raise ValueError('Frozen vertical analysis does not match independent reconstruction')
    if any(analysis.get(key) is not False for key in ('actionEligibility','executionEligible','acceptedAsCompletionEvidence','controlApplied')):
        raise ValueError('Frozen shadow analysis must not contain an execution permit')
    return dict(dossier=dossier,artifacts=artifacts,grid=grid,analysis=analysis,
        sourceEnvelope=envelope,sourceEnvelopeArtifacts=envelope_artifacts,
        sourceEnvelopeReviewState=candidate.get('reviewState'),region=region)


def _scene(value):
    if (not isinstance(value,dict) or type(value.get('pid')) is not int or value['pid']<=0 or
        not isinstance(value.get('creationTicks'),str) or not re.fullmatch(r'[0-9]{1,24}',value['creationTicks']) or
        int(value['creationTicks'])<=0 or not isinstance(value.get('executable'),str) or not value['executable']):return None
    return (value['pid'],value['creationTicks'],value['executable'].replace('\\','/').casefold())


def _stamp(value):
    if isinstance(value,str) and re.fullmatch(r'[0-9]{1,20}',value):
        stamp=int(value)
        if 0<stamp<2**64:return stamp
    return None


def validate_preflight_request(request):
    """Validate before any scene refresh or file/RPC work; return a copy."""
    if not isinstance(request,dict) or set(request)!=_REQUEST_FIELDS:
        raise ValueError('Vertical preflight accepts only its five immutable-reference fields')
    if not isinstance(request['evidenceId'],str) or not re.fullmatch(r'liftoff-[a-f0-9]{32}',request['evidenceId']) or not _sha(request['artifactSha256']):
        raise ValueError('Invalid vertical preflight evidence identity')
    if not _finite(request['riseMeters'],3) or request['riseMeters']<=0:
        raise ValueError('Vertical preflight requires a rise above zero and at most three metres')
    for name in ('commandId','expectedExecutorInstance'):
        if not isinstance(request[name],str) or not re.fullmatch(r'[A-Za-z0-9_.:-]{1,128}',request[name]):
            raise ValueError('Invalid vertical preflight '+name)
    return dict(request,riseMeters=float(request['riseMeters']))


def evaluate_vertical_preflight(workspace,request,executor_context):
    """Return a shadow report, with source blockers preserved and no authority.

    Context is a trusted snapshot from the sole executor, not an HTTP body:
    executorInstance, sceneProcessIdentity, settingsSha256, connected,
    quarantined, phase, diagnosticId, activeCameraJobId, maintenance, telemetry,
    telemetryReceivedMonotonic, telemetryTimestampAdvancedMonotonic and
    evaluatedMonotonic. Snapshot ages share one monotonic clock. The module
    neither refreshes state nor assumes a repeated sensor timestamp is progress.
    """
    request=validate_preflight_request(request)
    evidence=load_liftoff_evidence(workspace,request['evidenceId'],request['artifactSha256'])
    return evaluate_loaded_vertical_preflight(request,executor_context,evidence)


def evaluate_loaded_vertical_preflight(request,executor_context,evidence):
    """Use a trusted result of load_liftoff_evidence, never HTTP-provided data."""
    request=validate_preflight_request(request)
    if not isinstance(executor_context,dict):raise ValueError('Expected trusted executor preflight context')
    dossier=evidence['dossier'];analysis=evidence['analysis'];context=executor_context
    source_missing=list(analysis['missingPrerequisites'])
    reasons=list(source_missing);checks={}
    def check(name,passed,reason):
        checks[name]=passed is True
        if not passed:reasons.append(reason)
    check('executorInstanceMatches',context.get('executorInstance')==request['expectedExecutorInstance'],
        'executor_instance_changed_or_missing')
    check('evidenceExecutorInstanceMatches',context.get('executorInstance')==dossier.get('serviceInstances',{}).get('executor'),
        'evidence_executor_instance_changed_or_missing')
    check('connected',context.get('connected') is True,'executor_disconnected')
    check('idle',context.get('phase')=='idle','executor_not_idle')
    check('notQuarantined',context.get('quarantined') is False,'executor_quarantined_or_unknown')
    owner_keys=('diagnosticId','activeCameraJobId')
    check('noActiveOwner',all(key in context and context[key] is None for key in owner_keys),'control_owner_present_or_unknown')
    check('notInMaintenance',context.get('maintenance') is False,'maintenance_active_or_unknown')
    scene=_scene(context.get('sceneProcessIdentity'))
    check('sceneGenerationMatches',scene is not None and scene==_scene(dossier.get('sceneProcessIdentity')),
        'scene_process_generation_changed_or_unverified')
    check('settingsMatch',_sha(context.get('settingsSha256')) and context['settingsSha256']==dossier['probe']['settingsSha256'],
        'effective_settings_changed_or_unverified')
    check('riseMatchesFrozenAnalysis',abs(float(request['riseMeters'])-analysis['riseMeters'])<=1e-9,
        'vertical_request_differs_from_frozen_analysis')
    check('sourceEnvelopeReviewed',evidence['sourceEnvelopeReviewState']=='reviewed','source_envelope_review_pending')
    now=context.get('evaluatedMonotonic');received=context.get('telemetryReceivedMonotonic')
    advanced=context.get('telemetryTimestampAdvancedMonotonic')
    valid_time=lambda value:_finite(value,1e15) and value>=0
    cache_age=float(now-received) if valid_time(now) and valid_time(received) else None
    advance_age=float(now-advanced) if valid_time(now) and valid_time(advanced) else None
    check('telemetryCacheFresh',cache_age is not None and 0<=cache_age<=MAX_CACHE_AGE_SECONDS,'telemetry_cache_stale_future_or_missing')
    check('sensorTimestampAdvancing',advance_age is not None and 0<=advance_age<=MAX_CACHE_AGE_SECONDS,
        'telemetry_timestamp_not_advancing_or_unknown')
    telemetry=context.get('telemetry')
    if not isinstance(telemetry,dict):telemetry={}
    stamp=_stamp(telemetry.get('sensorTimestampNs'))
    observed=_stamp(dossier['probe']['bodyBefore'].get('sensorTimestampNs'))
    observation_age=(stamp-observed)/1e9 if stamp is not None and observed is not None else None
    check('observationFresh',observation_age is not None and 0<=observation_age<=MAX_OBSERVATION_AGE_SECONDS,
        'voxel_observation_stale_future_or_missing')
    check('grounded',telemetry.get('landed') is True,'vehicle_not_grounded_or_unknown')
    check('stationary',_finite(telemetry.get('speed'),1000) and 0<=telemetry['speed']<=.05,
        'vehicle_not_stationary_or_unknown')
    check('apiReleased',telemetry.get('apiControl') is False,'api_control_not_released_or_unknown')
    try:
        pose=normalize_pose(dict(pose=telemetry.get('position'),orientation=telemetry.get('orientation')))
        matches=compare_poses(pose,dossier['probe']['bodyAfter'],.01,.2)['matches']
    except (ValueError,KeyError,TypeError,OverflowError):matches=False
    check('bodyReferenceMatches',matches,'body_pose_changed_or_unverified')
    reasons=sorted(set(reasons))
    readiness=not reasons and analysis.get('conditionalReadiness') is True
    return dict(schemaVersion='1.0',scope='vertical_preflight_shadow_only',executionMode='shadow',
        commandId=request['commandId'],evidenceId=request['evidenceId'],artifactSha256=request['artifactSha256'],
        executorInstance=context.get('executorInstance'),riseMeters=float(request['riseMeters']),
        targetPose=copy.deepcopy(analysis['targetPose']),state='review_ready_shadow' if readiness else 'blocked',
        conditionalReadiness=readiness,blockReasons=reasons,sourceMissingPrerequisites=source_missing,
        liveChecks=checks,observationAgeSeconds=observation_age,telemetryCacheAgeSeconds=cache_age,
        timestampAdvanceAgeSeconds=advance_age,
        phases=[dict(phase=p['phase'],geometricCheck=p['geometricCheck'],
            rawCollisionStatus=p['result']['status'],occupiedIntersectionCount=p['result']['occupiedIntersectionCount'])
            for p in analysis['phases']],
        actionGranted=False,executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
        controlLeaseCreated=False,commandsSent=0,
        limitations=['Immutable diagnostics and cached state are checked without refreshing a sensor or issuing a movement.',
            'A review-ready shadow result is not an executable permit and never creates control ownership.',
            'Caller must take a final trusted context snapshot before returning or consuming this report.'])
