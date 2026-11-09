"""Pure, bounded contact/liftoff/airborne diagnostics; never a motion permit.

Ground contact is a separate, explicitly reviewed interpretation of retained
occupied cells. It never changes a voxel, a raw ``blocked`` result or the
airborne collision rule. Reflected scene/telemetry facts are caller attestations;
the collector must verify their provenance before passing them to this module.
"""
import copy
import hashlib
import json
import math
import re

from .contact_geometry import _grid, _point, _envelope, _swept
from .voxel_geometry import query_aabb

_AXES=('x','y','z')
_EPS=1e-9
_CHECKS=('singleControlOwnerVerified','homeRegistered','envelopeReviewed',
    'localizationBoundsReviewed','corridorReviewed','dynamicsStopPolicyReviewed',
    'telemetryGrounded','telemetryStationary','apiReleased','currentVehicleBinding')
_MAX_REVIEWED_CELLS=200000


def _finite(value,limit=1000000):
    if type(value) not in (int,float):return False
    try:return math.isfinite(value) and abs(value)<=limit
    except OverflowError:return False


def compute_grid_digest(grid):
    """Bind exact decoded cells and their frozen request/registration, not RLE."""
    _grid(grid)
    raw=json.dumps(grid['request'],sort_keys=True,separators=(',',':'),
        ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(raw)>1024*1024:raise ValueError('Grid request provenance exceeds bound')
    return hashlib.sha256(b'AUTMS-LIFTOFF-GRID-v1\0'+raw+b'\0'+grid['cellValues']).hexdigest()


def _number(value):
    if type(value) not in (int,float):raise ValueError('Expected finite bounded rise')
    try:valid=math.isfinite(value) and 0<=value<=3
    except OverflowError:valid=False
    if not valid:raise ValueError('Only a vertical rise from 0 to 3 metres is supported')
    return float(value)


def _stamp(value):
    if isinstance(value,str) and re.fullmatch(r'[0-9]{1,20}',value):
        result=int(value)
        if 0<result<2**64:return result
    return None


def _scene(value):
    if (not isinstance(value,dict) or type(value.get('pid')) is not int or value['pid']<=0 or
        not isinstance(value.get('creationTicks'),str) or not re.fullmatch(r'[0-9]{1,24}',value['creationTicks']) or int(value['creationTicks'])<=0 or
        not isinstance(value.get('executable'),str) or not 1<=len(value['executable'])<=4096):return None
    return (value['pid'],value['creationTicks'],value['executable'].replace('\\','/').casefold())


def _fresh(stamp,now,age):
    return stamp is not None and now is not None and 0<=now-stamp<=int(age*1e9)


def _occupied_cells(grid,bounds):
    """Exact closed-cell overlap, including touching faces; original indices kept."""
    offset=grid['globalToVehicleNedTranslation']
    if offset is None:return []
    nx,ny,nz=(grid['dimensions'][axis] for axis in _AXES)
    res=grid['request']['resolutionMeters'];coverage=grid['coverageGlobalNed']
    records=[]
    for index,value in enumerate(grid['cellValues']):
        if not value:continue
        j,remaining=divmod(index,nx*nz);k,i=divmod(remaining,nx)
        low=[coverage['min'][0]+i*res+offset[0],coverage['min'][1]+j*res+offset[1],
            coverage['max'][2]-(k+1)*res+offset[2]]
        high=[v+res for v in low]
        if all(low[a]<=bounds['max'][a]+_EPS and bounds['min'][a]<=high[a]+_EPS for a in range(3)):
            records.append((index,low,high))
    return records


def _prerequisites(facts,grid_digest,envelope):
    missing=[]
    scene=_scene(facts.get('sceneGeneration'))
    if scene is None:missing.append('scene_generation_unverified')
    if scene is None or _scene(facts.get('gridSceneGeneration'))!=scene:missing.append('grid_scene_generation_mismatch_or_missing')
    if scene is None or _scene(facts.get('envelopeSceneGeneration'))!=scene:missing.append('envelope_scene_generation_mismatch_or_missing')
    if facts.get('gridDigest')!=grid_digest:missing.append('grid_digest_mismatch_or_missing')
    config=facts.get('configurationSha256')
    if not isinstance(config,str) or not re.fullmatch(r'[a-f0-9]{64}',config):missing.append('configuration_binding_missing')
    age=facts.get('maxObservationAgeSeconds',5.)
    if not _finite(age,30) or not .1<=age<=30:
        raise ValueError('Evidence age limit must be between 0.1 and 30 seconds')
    now=_stamp(facts.get('evaluatedSensorTimestampNs'))
    observed=_stamp(facts.get('gridSensorTimestampNs'))
    if not _fresh(observed,now,age):missing.append('grid_observation_stale_future_or_missing')
    checks=facts.get('checks',{})
    if not isinstance(checks,dict):raise ValueError('Expected explicit prerequisite checks')
    for key in _CHECKS:
        if checks.get(key) is not True:missing.append('check_missing:'+key)
    if envelope['reviewState']!='reviewed':missing.append('geometry_envelope_review_pending')
    return missing,now,float(age),scene


def _support(facts,grid,grid_digest,now,age,scene):
    """Validate a bound reviewer attestation; annular candidates are insufficient."""
    result=dict(state='unverified',usable=False,reasons=[],reviewedCellCount=0,
        scope='explicit_reviewed_ground_cells_only; no_native_shape_certification',
        groundTopIntervalNed=None,executionEligible=False)
    value=facts.get('contactSupport')
    if not isinstance(value,dict):
        result['reasons']=['current_contact_support_review_missing'];return result,set()
    reasons=[]
    if value.get('state')!='reviewed' or value.get('attribution')!='reviewed_ground_support':
        reasons.append('contact_support_not_reviewed_ground')
    if scene is None or _scene(value.get('sceneGeneration'))!=scene:reasons.append('contact_scene_generation_mismatch')
    if scene is None or _scene(facts.get('gridSceneGeneration'))!=scene:reasons.append('contact_grid_scene_generation_mismatch')
    if value.get('gridDigest')!=grid_digest or facts.get('gridDigest')!=grid_digest:reasons.append('contact_grid_binding_mismatch')
    configuration=facts.get('configurationSha256')
    if (not isinstance(configuration,str) or not re.fullmatch(r'[a-f0-9]{64}',configuration) or
        value.get('configurationSha256')!=configuration):reasons.append('contact_configuration_binding_mismatch')
    if value.get('currentContactVerified') is not True:reasons.append('current_contact_not_verified')
    if not _fresh(_stamp(value.get('observationSensorTimestampNs')),now,age):reasons.append('contact_observation_stale_future_or_missing')
    refs=value.get('evidenceRefs')
    if (not isinstance(refs,list) or not 1<=len(refs)<=32 or
        not all(isinstance(v,str) and 0<len(v)<=1024 and v.strip()==v for v in refs)):
        reasons.append('contact_review_provenance_missing')
    normal=value.get('normalNed')
    if (not isinstance(normal,list) or len(normal)!=3 or
        any(not _finite(v) for v in normal) or
        any(abs(a-b)>1e-3 for a,b in zip(normal,(0.,0.,-1.)))):
        reasons.append('contact_support_normal_not_upward')
    interval=value.get('groundTopIntervalNed')
    valid_interval=(isinstance(interval,dict) and set(interval)=={'min','max'} and
        all(_finite(interval[k]) for k in interval) and
        0<=interval['max']-interval['min']<=grid['request']['resolutionMeters']+_EPS)
    if not valid_interval:reasons.append('contact_ground_interval_unsupported')
    indices=value.get('cellIndices')
    if (not isinstance(indices,list) or not 1<=len(indices)<=_MAX_REVIEWED_CELLS or
        any(type(v) is not int or not 0<=v<len(grid['cellValues']) for v in indices)):
        reasons.append('reviewed_contact_cell_indices_invalid');indices=[]
    elif len(set(indices))!=len(indices) or any(not grid['cellValues'][v] for v in indices):
        reasons.append('reviewed_contact_cells_duplicate_or_unoccupied')
    if reasons:
        result['reasons']=reasons;return result,set()
    result.update(state='reviewed_attestation',usable=True,reviewedCellCount=len(indices),
        groundTopIntervalNed=copy.deepcopy(interval),evidenceRefs=copy.deepcopy(refs),
        reasons=['bound_reviewer_attestation_only_not_motion_authority'])
    return result,set(indices)


def analyze_liftoff(grid,body_pose,geometry_envelope,request=None):
    """Partition a bounded vertical rise while retaining every occupied cell.

    request fields: riseMeters (default 3), optional handoverRiseMeters,
    optional targetPose (must equal the vertical target), facts. The facts
    schema is described by ``_prerequisites`` / ``_support`` and is returned as
    explicit missing prerequisites. This function does not read the system clock.
    """
    _grid(grid);body=_point(body_pose);env=_envelope(geometry_envelope)
    request={} if request is None else request
    if not isinstance(request,dict) or set(request)-{'riseMeters','handoverRiseMeters','targetPose','facts'}:
        raise ValueError('Unsupported vertical diagnostic request')
    rise=_number(request.get('riseMeters',3.));target=dict(body,z=body['z']-rise)
    if 'targetPose' in request:
        specified=_point(request['targetPose'])
        if any(abs(specified[a]-target[a])>_EPS for a in _AXES):
            raise ValueError('Horizontal motion, descent, or inconsistent target is unsupported')
    facts=request.get('facts',{})
    if not isinstance(facts,dict):raise ValueError('Expected structured prerequisite facts')
    if len(json.dumps(facts,allow_nan=False).encode('utf-8'))>4*1024*1024:raise ValueError('Prerequisite facts exceed bound')
    fingerprint=compute_grid_digest(grid)
    missing,now,age,scene=_prerequisites(facts,fingerprint,env)
    support,reviewed=_support(facts,grid,fingerprint,now,age,scene)
    missing.extend(support['reasons'] if not support['usable'] else [])
    if grid['globalToVehicleNedTranslation'] is None:missing.append('vehicle_frame_registration_missing')
    if rise==0:missing.append('zero_rise_not_a_liftoff_action')
    preview=[]
    tested=sorted(set([index*.25 for index in range(int(math.floor(rise/.25))+1)]+[rise]))
    for height in tested:
        position=dict(body,z=body['z']-height)
        bounds=_swept(position,target,env,'vertical-after-rise-'+str(height))
        preview.append(dict(riseMeters=height,startPose=position,sweptBounds=bounds,result=query_aabb(grid,bounds)))
    first=next((v for v in preview if v['result']['status']=='free_sampled' and v['result']['coverageComplete']),None)
    if 'handoverRiseMeters' in request:
        split=_number(request['handoverRiseMeters'])
        if split>rise:raise ValueError('Handover cannot exceed requested vertical rise')
        handover_state='explicit_diagnostic_split'
    else:
        split=first['riseMeters'] if first else rise
        handover_state='sampled_candidate' if first else 'unknown'
    middle=dict(body,z=body['z']-split)
    phases=[]
    for name,start,end in (('initial_contact',body,body),('liftoff',body,middle),('airborne',middle,target)):
        bounds=_swept(start,end,env,name)
        raw=query_aabb(grid,bounds)
        occupied=_occupied_cells(grid,bounds)
        allowed=[]
        if name!='airborne' and support['usable']:
            top=support['groundTopIntervalNed']['min']
            allowed=[index for index,lo,hi in occupied if index in reviewed and lo[2]>=top-_EPS]
        total=len(occupied);unexplained=total-len(allowed)
        count_matches=total==raw['occupiedIntersectionCount']
        if raw['status']=='free_sampled':state='free_sampled'
        elif raw['status']=='unknown':state='unknown'
        elif support['usable'] and name!='airborne' and not unexplained and total and raw['coverageComplete'] and count_matches:
            state='contact_explained'
        else:state='blocked'
        if state not in ('free_sampled','contact_explained'):missing.append('phase_'+name+'_'+state)
        if not count_matches:missing.append('phase_'+name+'_intersection_count_unverified')
        phases.append(dict(phase=name,startPose=copy.deepcopy(start),endPose=copy.deepcopy(end),
            sweptBounds=bounds,result=raw,geometricCheck=state,
            allowedContact=dict(applicableDuringPhase=name!='airborne',reviewUsable=support['usable'],
                retainedOccupiedIntersections=raw['occupiedIntersectionCount'],classifiedGroundIntersections=len(allowed),
                unexplainedIntersections=unexplained,
                classificationDigest=hashlib.sha256(','.join(str(v) for v in allowed).encode('ascii')).hexdigest(),
                rawCollisionResultUnchanged=True),
            executionEligible=False,controlApplied=False))
    missing=sorted(set(missing))
    return dict(schemaVersion='1.0',scope='vertical_liftoff_phase_shadow_diagnostic',executionMode='shadow',
        frame='vehicle_local_ned',gridDigest=fingerprint,bodyPose=body,targetPose=target,riseMeters=rise,
        envelope=env,sourceGridCells=len(grid['cellValues']),occupiedCellsRetained=sum(grid['cellValues']),
        phases=phases,airbornePreviews=preview,
        handover=dict(state=handover_state,riseMeters=split if handover_state!='unknown' else None,
            diagnosticSplitRiseMeters=split,completeTakeoffPathVerified=False),
        contactSupport=support,missingPrerequisites=missing,conditionalReadiness=not missing,
        actionEligibility=False,executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
        limitations=['Caller facts require external provenance verification; booleans are not sensors.',
            'Allowed contact interprets retained reviewed ground cells only; it never changes raw blocked results.',
            'Continuous swept AABBs overapproximate geometry; contact dynamics and native shape state are not simulated.',
            'All outputs remain shadow; no flight control command or executable permit is produced.'])
