"""Bounded read-only scene registration and collision snapshot (Python 3.8+).

No image, flight, camera mutation, pause, reset, or vehicle-pose write API is
used. A voxel snapshot includes the vehicle and any dynamic actors. Registration
matches one stationary named vehicle to its exact same-named scene actor; missing
correspondence never falls back to an assumed global/local NED identity.
"""
import copy
import hashlib
import json
import math
from pathlib import Path
import re

from .camera_geometry import compare_poses, normalize_pose
from .voxel_geometry import request_from_bounds, validate_request, decode_binvox, grid_summary, query_aabb


_AXES=('x','y','z')
_LOCAL_BOUNDS=dict(min=[-6.,-6.,-4.],max=[6.,6.,4.])
_RESOLUTION=.25


def _number(value):
    if type(value) not in (int,float) or not math.isfinite(value) or abs(value)>1000000:
        raise ValueError('Scene probe requires bounded finite coordinates')
    return float(value)


def _vector(value):
    return {axis:_number(getattr(value,axis+'_val')) for axis in _AXES}


def _pose(value):
    q=value.orientation
    return normalize_pose(dict(pose=_vector(value.position),orientation=dict(
        w=_number(q.w_val),x=_number(q.x_val),y=_number(q.y_val),z=_number(q.z_val))))


def _body(client):
    state=client.getMultirotorState(vehicle_name='')
    stamp=state.timestamp
    if type(stamp) is not int or stamp<=0:
        raise ValueError('Scene probe requires a positive integer simulator timestamp')
    pose=_pose(state.kinematics_estimated)
    velocity=_vector(state.kinematics_estimated.linear_velocity)
    speed=math.sqrt(sum(value*value for value in velocity.values()))
    api=client.isApiControlEnabled(vehicle_name='')
    if (type(state.landed_state) is not int or state.landed_state!=0 or api is not False or speed>.05):
        raise ValueError('Scene probe requires stationary grounded vehicle with API control released')
    return dict(pose,sensorTimestampNs=str(stamp),landed=True,apiControl=False,speed=speed,
        linearVelocity=velocity,source='getMultirotorState.kinematics_estimated',frame='vehicle_local_ned')


def _settings(client):
    raw=client.getSettingsString()
    if not isinstance(raw,str) or len(raw.encode('utf-8'))>1024*1024:
        raise ValueError('Missing or oversized effective AirSim settings')
    if not isinstance(json.loads(raw),dict): raise ValueError('AirSim settings must be a JSON object')
    return raw,hashlib.sha256(raw.encode('utf-8')).hexdigest()


def _pair(client):
    """Read both frames; a failed identity lookup leaves global diagnostics only."""
    sample=dict(defaultVehiclePose=_pose(client.simGetVehiclePose(vehicle_name='')),reasons=[])
    try:
        names=client.listVehicles()
        if (not isinstance(names,list) or len(names)!=1 or not isinstance(names[0],str) or
            not 1<=len(names[0])<=200 or names[0]!=names[0].strip() or any(ord(c)<32 for c in names[0])):
            sample['reasons'].append('single_named_vehicle_not_identified')
            return sample
        name=names[0]
        sample['vehicleName']=name
        sample['namedVehiclePose']=_pose(client.simGetVehiclePose(vehicle_name=name))
        actors=client.simListSceneObjects('^'+re.escape(name)+'$')
        if not isinstance(actors,list) or actors!=[name]:
            sample['reasons'].append('exact_same_named_actor_not_unique')
            return sample
        sample['actorName']=name
        sample['globalBodyPose']=_pose(client.simGetObjectPose(name))
    except (ValueError,TypeError,AttributeError) as error:
        sample['reasons'].append('actor_pair_pose_invalid:'+type(error).__name__)
    except Exception as error:
        sample['reasons'].append('actor_pair_read_unavailable:'+type(error).__name__)
    return sample


def _paired_registration(before,after,body_before,body_after):
    reasons=list(before['reasons'])+list(after['reasons'])
    for sample,body in ((before,body_before),(after,body_after)):
        if not compare_poses(sample['defaultVehiclePose'],body,.01,.2)['matches']:
            reasons.append('vehicle_pose_body_estimate_mismatch')
        named=sample.get('namedVehiclePose')
        if named and not compare_poses(sample['defaultVehiclePose'],named,.01,.2)['matches']:
            reasons.append('default_named_vehicle_pose_mismatch')
        global_pose=sample.get('globalBodyPose')
        if global_pose and not compare_poses(dict(global_pose,pose=sample['defaultVehiclePose']['pose']),
                sample['defaultVehiclePose'],0,.1)['matches']:
            reasons.append('global_vehicle_axes_not_aligned')
    if before.get('vehicleName')!=after.get('vehicleName') or before.get('actorName')!=after.get('actorName'):
        reasons.append('vehicle_actor_identity_changed')
    for key in ('defaultVehiclePose','namedVehiclePose','globalBodyPose'):
        if key in before and key in after and not compare_poses(before[key],after[key],.01,.2)['matches']:
            raise ValueError('Scene probe coordinate/body drift during bracketing: '+key)
    if reasons or not before.get('globalBodyPose') or not before.get('actorName'):
        return dict(state='unknown',method='paired_vehicle_actor_pose',reasons=sorted(set(reasons)),
            sameActorConfirmed=False,stationaryVerified=False,evidenceRefs=['registration.json'],
            localQueriesEligible=False,executionEligible=False)
    return dict(state='verified',method='paired_vehicle_actor_pose',reasons=[],
        actorName=before['actorName'],vehicleName=before['vehicleName'],sameActorConfirmed=True,
        stationaryVerified=True,globalBodyPose=before['globalBodyPose'],
        vehicleBodyPose=before['defaultVehiclePose'],evidenceRefs=['registration.json'],
        localQueriesEligible=True,executionEligible=False,
        scope='stationary paired-frame transform only; not home, calibration or collision clearance')


def _candidate_boxes(region,body_pose):
    if not isinstance(region,dict): raise ValueError('Missing frozen region')
    envelope=region.get('envelope',{})
    values={key:_number(envelope.get(key)) for key in
        ('bodyRadiusMeters','localizationXYMeters','localizationZMeters','safetyMeters')}
    if values['bodyRadiusMeters']<=0 or any(value<0 or value>10 for value in values.values()):
        raise ValueError('Invalid provisional region envelope')
    xy=values['bodyRadiusMeters']+values['localizationXYMeters']+values['safetyMeters']
    z=values['bodyRadiusMeters']+values['localizationZMeters']+values['safetyMeters']
    margin=[xy,xy,z]
    nodes=region.get('observationCandidates')
    if not isinstance(nodes,list) or not 1<=len(nodes)<=8: raise ValueError('Expected bounded observation candidates')
    positions=[]
    boxes=[]
    ids=set()
    def add(identifier,a,b):
        if not isinstance(identifier,str) or not identifier or identifier in ids:
            raise ValueError('Candidate box IDs must be unique')
        ids.add(identifier)
        boxes.append(dict(id=identifier,min=[min(x,y)-m for x,y,m in zip(a,b,margin)],
                          max=[max(x,y)+m for x,y,m in zip(a,b,margin)]))
    for node in nodes:
        position=node.get('position',{})
        p=[_number(position.get(axis)) for axis in _AXES]
        positions.append(p)
        add(node.get('id'),p,p)
    body=[_number(body_pose[axis]) for axis in _AXES]
    add('takeoff-transition',body,positions[0])
    for index in range(1,len(positions)): add('connection-'+str(index),positions[index-1],positions[index])
    return boxes


def collect_scene_probe(client,output_dir,region,vector_factory,profile='local_corridor_v1'):
    """Save one bounded collision artifact and its bracketing registration reads.

    The caller owns the new job directory and surrounding execution exclusion.
    Output files are unpublished until all checks pass. Failure may leave forensic
    files; callers must keep their job failed and must not adopt those artifacts.
    """
    profiles={'local_corridor_v1':(_LOCAL_BOUNDS,_RESOLUTION),
              'ground_contact_v1':(dict(min=[-3.,-3.,-3.],max=[3.,3.,3.]),.125)}
    if profile not in profiles: raise ValueError('Unregistered fixed scene-probe profile')
    local_bounds,resolution=profiles[profile]
    folder=Path(output_dir)
    if folder.exists() and (folder.is_symlink() or not folder.is_dir() or any(folder.iterdir())):
        raise ValueError('Scene probe requires a new empty job directory')
    folder.mkdir(parents=True,exist_ok=True)
    folder=folder.resolve()
    def save(name,value):
        (folder/name).write_text(json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2),encoding='utf-8')

    body_before=_body(client)
    settings_raw,settings_hash=_settings(client)
    pair_before=_pair(client)
    # Preflight identity correspondence selects the sampling location; final
    # registration is confirmed only after the full export has been bracketed.
    provisional=_paired_registration(pair_before,pair_before,body_before,body_before)
    if provisional['state']=='verified':
        offset=[provisional['globalBodyPose']['pose'][axis]-provisional['vehicleBodyPose']['pose'][axis]
                for axis in _AXES]
        bounds={key:[value+shift for value,shift in zip(local_bounds[key],offset)] for key in ('min','max')}
    else:
        bounds=copy.deepcopy(local_bounds)
    request=request_from_bounds(bounds,resolution,dict(state='unknown',reasons=['registration_bracketing_pending']))
    request.update(boundsVehicleLocalNed=copy.deepcopy(local_bounds),collectionProfile=profile,
        centerSelection='paired_vehicle_actor_offset' if provisional['state']=='verified' else 'global_origin_diagnostic_only',
        parametersFrozenBeforeRpc=True)
    # Keep the SDK bytes: Windows text-mode newline conversion would otherwise
    # make the file digest differ from settingsSha256 despite identical JSON.
    (folder/'settings.json').write_bytes(settings_raw.encode('utf-8'))
    save('voxel_request.json',request)
    collision=folder/'collision.binvox'
    center=request['centerGlobalNed'];size=request['sizeMeters']
    response=client.simCreateVoxelGrid(vector_factory(*(center[axis] for axis in _AXES)),
        *(size[axis] for axis in _AXES),request['resolutionMeters'],str(collision))
    if response is not True: raise ValueError('Collision snapshot RPC did not confirm success')
    _,_,_,shape,_=validate_request(request)
    maximum=2*math.prod(shape)+2048
    if (not collision.is_file() or collision.is_symlink() or collision.resolve().parent!=folder or
            collision.stat().st_size>maximum):
        raise ValueError('Missing, unsafe, or oversized collision snapshot artifact')
    pair_after=_pair(client)
    body_after=_body(client)
    _,settings_after_hash=_settings(client)
    if int(body_after['sensorTimestampNs'])<=int(body_before['sensorTimestampNs']):
        raise ValueError('Scene probe requires increasing simulator timestamps')
    if not compare_poses(body_before,body_after,.01,.2)['matches']:
        raise ValueError('Scene probe vehicle moved during collision export')
    if settings_after_hash!=settings_hash: raise ValueError('Effective AirSim settings changed during collision export')
    registration=_paired_registration(pair_before,pair_after,body_before,body_after)
    request['frameRegistration']=copy.deepcopy(registration)
    request['registrationFinalizedAfterCapture']=True
    grid=decode_binvox(collision.read_bytes(),request)
    boxes=_candidate_boxes(region,body_after['pose'])
    candidates=[]
    for candidate in boxes:
        result=query_aabb(grid,candidate,frame='vehicle_local_ned')
        result['boundsVehicleLocalNed']=dict(min=candidate['min'],max=candidate['max'])
        candidates.append(result)
    registration_record=dict(registration,before=pair_before,after=pair_after,
        inputSettingsSha256=settings_hash,bodyEstimateSynchronized=False)
    save('registration.json',registration_record)
    save('voxel_request.json',request)
    save('body_samples.json',dict(before=body_before,after=body_after,poseComparison=compare_poses(body_before,body_after,.01,.2),
        bracketingReadsSynchronized=False,vehiclePoseSamples=dict(before=pair_before,after=pair_after)))
    return dict(registration=registration_record,bodyBefore=body_before,bodyAfter=body_after,
        settingsSha256=settings_hash,request=request,gridSummary=grid_summary(grid),candidates=candidates,
        files=['settings.json','registration.json','voxel_request.json','collision.binvox','body_samples.json'],
        executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
        collisionScope='simple collision snapshot includes own vehicle and dynamic actors; not free-space clearance')
