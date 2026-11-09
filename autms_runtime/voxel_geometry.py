"""Decode AirSim collision snapshots without interpreting BINVOX as a NED map.

Audited local AirSim source: Unreal/Plugins/AirSim/Source/WorldSimApi.cpp,
createVoxelGrid (193ff), and NedTransform.cpp. The RPC center is GLOBAL NED;
samples are axis-aligned Unreal boxes with ECC_Pawn and bTraceComplex=false.
Linear cell order is i + nx*(k+nz*j), and k increases UP, opposite NED z.
The writer's translate/scale omit the requested center and are not a standard
metric BINVOX transform. Geometry comes only from the frozen RPC request.

These are simple-collision snapshots, including any present vehicle/dynamic
actors. A free sampled volume does not grant movement or region promotion.
"""
import copy
import io
import math

from .camera_geometry import compare_poses, normalize_pose

MAX_CELLS=2_000_000
AXES=('x','y','z')


def _number(value):
    if type(value) not in (int,float) or not math.isfinite(value) or abs(value)>1_000_000:
        raise ValueError('Voxel geometry requires bounded finite numbers')
    return float(value)


def _point(value):
    if not isinstance(value,dict) or set(value)!=set(AXES):
        raise ValueError('Expected explicit xyz coordinates')
    return [_number(value[k]) for k in AXES]


def _box(value):
    if not isinstance(value,dict): raise ValueError('Expected AABB')
    low,high=value.get('min'),value.get('max')
    if (not isinstance(low,list) or not isinstance(high,list) or len(low)!=3 or len(high)!=3):
        raise ValueError('Expected three AABB min/max values')
    low,high=[_number(v) for v in low],[_number(v) for v in high]
    if any(a>=b for a,b in zip(low,high)): raise ValueError('AABB must have positive extent')
    return dict(min=low,max=high)


def _registration_offset(registration):
    if not isinstance(registration,dict): raise ValueError('Missing frame registration state')
    if registration.get('state')=='unknown': return None
    if (registration.get('state')!='verified' or registration.get('method')!='paired_vehicle_actor_pose' or
        registration.get('sameActorConfirmed') is not True or registration.get('stationaryVerified') is not True or
        not isinstance(registration.get('actorName'),str) or not 1<=len(registration['actorName'])<=200 or
        not isinstance(registration.get('evidenceRefs'),list) or not registration['evidenceRefs'] or
        not all(isinstance(v,str) and v.strip() for v in registration['evidenceRefs'])):
        raise ValueError('Verified frame registration requires an identified stationary actor and evidence')
    global_pose=normalize_pose(registration.get('globalBodyPose'))
    local_pose=normalize_pose(registration.get('vehicleBodyPose'))
    same_orientation=compare_poses(dict(global_pose,pose=local_pose['pose']),local_pose,0,.1)
    if not same_orientation['matches']:
        raise ValueError('Global and vehicle NED registration must have the same axes')
    return [_number(local_pose['pose'][k]-global_pose['pose'][k]) for k in AXES]


def validate_request(request):
    if (not isinstance(request,dict) or request.get('schemaVersion')!='1.0' or
        request.get('frame')!='airsim_global_ned'):
        raise ValueError('Voxel request requires explicit global NED coordinates')
    center=_point(request.get('centerGlobalNed'))
    sizes=request.get('sizeMeters')
    if (not isinstance(sizes,dict) or set(sizes)!=set(AXES) or
        any(type(sizes[k]) is not int or not 1<=sizes[k]<=64 for k in AXES)):
        raise ValueError('AirSim voxel dimensions must be integral metres from 1 to 64')
    res=_number(request.get('resolutionMeters'))
    if not .01<=res<=1:
        raise ValueError('Unsupported voxel resolution')
    shape=[]
    for axis in AXES:
        cells=sizes[axis]/res
        if abs(cells-round(cells))>1e-7:
            raise ValueError('Size/resolution must be integral; do not use native truncation')
        shape.append(int(round(cells)))
    if math.prod(shape)>MAX_CELLS:
        raise ValueError('Voxel request exceeds bounded cell count')
    offset=_registration_offset(request.get('frameRegistration'))
    return center,[sizes[k] for k in AXES],res,shape,offset


def request_from_bounds(bounds_global,resolution_m,frame_registration=None):
    """Enclose a global-NED box, compensating the native half-cell asymmetry."""
    bounds=_box(bounds_global)
    res=_number(resolution_m)
    sizes=[max(1,int(math.ceil(b-a))) for a,b in zip(bounds['min'],bounds['max'])]
    # Native n/2 is INTEGER division: odd lattices are centered, even lattices
    # are shifted by half a cell. Correct only even dimensions.
    center=[(a+b)/2 for a,b in zip(bounds['min'],bounds['max'])]
    request=dict(schemaVersion='1.0',frame='airsim_global_ned',centerGlobalNed=dict(zip(AXES,center)),
        sizeMeters=dict(zip(AXES,sizes)),resolutionMeters=res,
        frameRegistration=copy.deepcopy(frame_registration if frame_registration is not None else dict(state='unknown')),
        requestedBoundsGlobalNed=bounds)
    _,_,_,shape,_=validate_request(request)
    center=[value+(sign*res/2 if n%2==0 else 0.) for value,n,sign in zip(center,shape,(1,1,-1))]
    request['centerGlobalNed']=dict(zip(AXES,center))
    validate_request(request)
    return request


def decode_binvox(raw,request):
    """Decode the exact request dimensions. Return bytes; use grid_summary for JSON."""
    center,sizes,res,shape,offset=validate_request(request)
    total=math.prod(shape)
    if not isinstance(raw,bytes) or len(raw)>2*total+2048:
        raise ValueError('Invalid or oversized BINVOX artifact')
    stream=io.BytesIO(raw)
    first=stream.readline(1025)
    if first.rstrip(b'\r\n')!=b'#binvox 1': raise ValueError('Unsupported BINVOX version')
    header={}
    while True:
        line=stream.readline(1025)
        if not line or len(line)>1024 or stream.tell()>2048: raise ValueError('Invalid BINVOX header')
        parts=line.decode('ascii').strip().split()
        if parts==['data']: break
        if not parts or parts[0] not in ('dim','translate','scale') or parts[0] in header:
            raise ValueError('Unknown or duplicate BINVOX header')
        header[parts[0]]=parts[1:]
    if set(header)!=set(('dim','translate','scale')): raise ValueError('Incomplete BINVOX header')
    if (len(header['dim'])!=3 or any(not v.isascii() or not v.isdecimal() for v in header['dim']) or
        [int(v) for v in header['dim']]!=[shape[0],shape[2],shape[1]]):
        raise ValueError('BINVOX dimensions do not match native x,z,y request order')
    if (len(header['translate'])!=3 or len(header['scale'])!=1 or
        not all(math.isfinite(float(v)) for k in ('translate','scale') for v in header[k]) or
        float(header['scale'][0])<=0):
        raise ValueError('Invalid BINVOX transform header')
    payload=stream.read()
    if not payload or len(payload)%2: raise ValueError('Truncated BINVOX RLE')
    values=bytearray()
    for index in range(0,len(payload),2):
        value,count=payload[index:index+2]
        if value not in (0,1) or len(values)+count>total: raise ValueError('Invalid BINVOX RLE value/count')
        # The native encoder can emit zero runs after a 255-cell boundary.
        values.extend(bytes((value,))*count)
    if len(values)!=total: raise ValueError('Incomplete BINVOX cell coverage')
    # C++ ncells/2 truncates before subtraction, including for float loop i.
    half=[n//2 for n in shape]
    low=[center[0]-(half[0]+.5)*res,center[1]-(half[1]+.5)*res,
         center[2]-(shape[2]-.5-half[2])*res]
    high=[center[0]+(shape[0]-.5-half[0])*res,center[1]+(shape[1]-.5-half[1])*res,
          center[2]+(half[2]+.5)*res]
    return dict(schemaVersion='1.0',request=copy.deepcopy(request),dimensions=dict(zip(AXES,shape)),
        coverageGlobalNed=dict(min=low,max=high),globalToVehicleNedTranslation=offset,
        cellValues=bytes(values),occupiedCellCount=sum(values),headerTransformIgnored=True,
        collisionScope='ECC_Pawn; simple collision; snapshot including present actors',executionEligible=False)


def grid_summary(grid):
    result=copy.deepcopy({k:v for k,v in grid.items() if k!='cellValues'})
    result['cellCount']=len(grid['cellValues'])
    return result


def query_aabb(grid,candidate,frame='vehicle_local_ned'):
    """Conservative CLOSED-AABB intersection, including boundary-touching voxels."""
    bounds=_box(candidate)
    result=dict(candidateId=candidate.get('id'),frame=frame,status='unknown',coverageComplete=False,
        intersectingCellCount=0,occupiedIntersectionCount=0,reasons=[],executionEligible=False,
        acceptedAsCompletionEvidence=False,collisionScope=grid['collisionScope'])
    if frame=='vehicle_local_ned':
        offset=grid['globalToVehicleNedTranslation']
        if offset is None:
            result['reasons']=['global_vehicle_frame_unregistered'];return result
        bounds={key:[v-d for v,d in zip(bounds[key],offset)] for key in ('min','max')}
    elif frame!='airsim_global_ned':
        raise ValueError('Voxel query requires an explicit global or vehicle-local NED frame')
    coverage=grid['coverageGlobalNed']
    complete=all(coverage['min'][i]<=bounds['min'][i] and bounds['max'][i]<=coverage['max'][i] for i in range(3))
    result['coverageComplete']=complete
    if any(bounds['max'][i]<coverage['min'][i] or bounds['min'][i]>coverage['max'][i] for i in range(3)):
        result['reasons']=['candidate_outside_sampled_grid'];return result
    nx,ny,nz=(grid['dimensions'][axis] for axis in AXES)
    res=grid['request']['resolutionMeters']
    # u,v,w increase along Unreal's +x,+y,+z; w reverses the global NED z.
    low=[bounds['min'][0]-coverage['min'][0],bounds['min'][1]-coverage['min'][1],coverage['max'][2]-bounds['max'][2]]
    high=[bounds['max'][0]-coverage['min'][0],bounds['max'][1]-coverage['min'][1],coverage['max'][2]-bounds['min'][2]]
    ranges=[range(max(0,int(math.ceil(a/res-1-1e-9))),min(n-1,int(math.floor(b/res+1e-9)))+1)
            for a,b,n in zip(low,high,(nx,ny,nz))]
    occupied=0
    for j in ranges[1]:
        for k in ranges[2]:
            for i in ranges[0]: occupied+=grid['cellValues'][i+nx*(k+nz*j)]
    result.update(intersectingCellCount=math.prod(len(v) for v in ranges),occupiedIntersectionCount=occupied)
    if occupied:
        result.update(status='blocked',reasons=['sampled_pawn_blocking_collision_intersection'])
    elif complete:
        result.update(status='free_sampled',reasons=['no_pawn_blocking_overlap_in_sampled_cells',
            'snapshot_only_not_a_motion_authorization'])
    else:
        result['reasons']=['candidate_not_fully_covered_by_sampled_grid']
    return result
