"""Offline contact/airborne diagnostics on an unchanged collision snapshot.

No occupied cells are removed or attributed to ground/vehicle. An annular flat
surface is only a candidate: it cannot register home or certify a collision
envelope. All trajectory queries use the complete swept AABB, and the omitted
contact segment remains explicit when suggesting an airborne handover.
"""
import math

from .voxel_geometry import validate_request, query_aabb

_AXES=('x','y','z')
_EPS=1e-9
_MAX_ANNULUS_COLUMNS=100000
_RISES=tuple(index*.25 for index in range(13))


def _number(value):
    if type(value) not in (int,float): raise ValueError('Expected a finite bounded number')
    try: valid=math.isfinite(value) and abs(value)<=1000000
    except OverflowError: valid=False
    if not valid: raise ValueError('Expected a finite bounded number')
    return float(value)


def _point(value):
    if not isinstance(value,dict) or set(value)!=set(_AXES): raise ValueError('Expected an explicit xyz point')
    return {axis:_number(value[axis]) for axis in _AXES}


def _envelope(value):
    keys=('bodyRadiusMeters','localizationXYMeters','localizationZMeters','safetyMeters')
    if not isinstance(value,dict) or value.get('reviewState') not in ('provisional','reviewed'):
        raise ValueError('Expected an explicitly reviewed or provisional envelope')
    numbers={key:_number(value.get(key)) for key in keys}
    if numbers['bodyRadiusMeters']<=0 or any(not 0<=number<=10 for number in numbers.values()):
        raise ValueError('Invalid envelope dimensions')
    return dict(numbers,reviewState=value['reviewState'],
        xyMarginMeters=numbers['bodyRadiusMeters']+numbers['localizationXYMeters']+numbers['safetyMeters'],
        zMarginMeters=numbers['bodyRadiusMeters']+numbers['localizationZMeters']+numbers['safetyMeters'])


def _grid(grid):
    if not isinstance(grid,dict): raise ValueError('Expected a decoded voxel grid')
    center,sizes,res,shape,offset=validate_request(grid.get('request'))
    if (grid.get('dimensions')!=dict(zip(_AXES,shape)) or not isinstance(grid.get('cellValues'),bytes) or
        len(grid['cellValues'])!=math.prod(shape) or any(v not in (0,1) for v in grid['cellValues']) or
        grid.get('globalToVehicleNedTranslation')!=offset):
        raise ValueError('Decoded voxel dimensions/data/registration mismatch')
    half=[n//2 for n in shape]
    low=[center[0]-(half[0]+.5)*res,center[1]-(half[1]+.5)*res,center[2]-(shape[2]-.5-half[2])*res]
    high=[center[0]+(shape[0]-.5-half[0])*res,center[1]+(shape[1]-.5-half[1])*res,center[2]+(half[2]+.5)*res]
    coverage=grid.get('coverageGlobalNed')
    if (not isinstance(coverage,dict) or any(len(coverage.get(key,[]))!=3 or
        any(abs(_number(a)-b)>_EPS for a,b in zip(coverage[key],expected))
        for key,expected in (('min',low),('max',high)))):
        raise ValueError('Decoded voxel coverage does not match its frozen request')
    return res,shape,offset,low,high


def _surface(grid,body,envelope,res,shape,offset,low,high):
    inner=max(1.,envelope['bodyRadiusMeters']+envelope['safetyMeters'])
    outer=inner+1.
    result=dict(state='unknown',scope='annular_surface_candidate_not_registered_ground',
        annulusInnerRadiusMeters=inner,annulusOuterRadiusMeters=outer,
        expectedColumns=0,coveredColumns=0,supportedColumns=0,supportRatio=0.,
        resolutionUncertaintyMeters=res,coverageComplete=False,topFaceRangeNed=None,
        terrainSurfaceIntervalNed=None,bodyAltitudeIntervalMeters=None,planeSpreadMeters=None,
        minimumPlaneClearRiseMeters=None,reasons=[],executionEligible=False)
    if offset is None:
        result['reasons']=['global_vehicle_frame_unregistered'];return result
    low=[a+b for a,b in zip(low,offset)];high=[a+b for a,b in zip(high,offset)]
    nx,ny,nz=shape
    ranges=[]
    for axis in range(2):
        origin=body[_AXES[axis]]
        start=int(math.ceil((origin-outer-low[axis])/res-.5-_EPS))
        end=int(math.floor((origin+outer-low[axis])/res-.5+_EPS))
        ranges.append(range(start,end+1))
    if len(ranges[0])*len(ranges[1])>_MAX_ANNULUS_COLUMNS:
        result['reasons']=['surface_column_budget_exceeded'];return result
    band=[body['z']-.5,body['z']+1.]
    result['searchBandNed']=dict(min=band[0],max=band[1])
    all_coverage=(all(low[i]<=body[_AXES[i]]-outer and body[_AXES[i]]+outer<=high[i] for i in range(2)) and
                  low[2]<=band[0]-res and band[1]+res<=high[2])
    top_faces=[]
    above_not_free=0
    for j in ranges[1]:
        for i in ranges[0]:
            x=low[0]+(i+.5)*res;y=low[1]+(j+.5)*res
            radius=math.hypot(x-body['x'],y-body['y'])
            if not inner-_EPS<=radius<=outer+_EPS: continue
            result['expectedColumns']+=1
            if not (0<=i<nx and 0<=j<ny): continue
            result['coveredColumns']+=1
            highest=None
            for k in range(nz-1,-1,-1):
                z=high[2]-(k+1)*res
                if (band[0]-_EPS<=z and z+res<=band[1]+_EPS and
                    grid['cellValues'][i+nx*(k+nz*j)]):
                    highest=(k,z);break
            if highest is None: continue
            k,z=highest
            if k+1>=nz or grid['cellValues'][i+nx*(k+1+nz*j)]:
                above_not_free+=1;continue
            top_faces.append(z)
    result.update(coverageComplete=all_coverage,
        supportedColumns=len(top_faces),supportRatio=len(top_faces)/max(1,result['expectedColumns']))
    reasons=[]
    if not all_coverage or result['coveredColumns']!=result['expectedColumns']: reasons.append('annulus_or_search_band_not_fully_covered')
    if result['expectedColumns']<16: reasons.append('insufficient_annular_columns')
    if result['supportRatio']<.9: reasons.append('insufficient_annular_surface_support')
    if above_not_free: reasons.append('some_candidate_columns_lack_free_cell_above')
    if top_faces:
        first,last=min(top_faces),max(top_faces)
        result.update(topFaceRangeNed=dict(min=first,max=last),planeSpreadMeters=last-first,
            terrainSurfaceIntervalNed=dict(min=first,max=last+res),
            bodyAltitudeIntervalMeters=dict(min=first-body['z'],max=last+res-body['z']),
            minimumPlaneClearRiseMeters=max(0.,body['z']+envelope['zMarginMeters']-first))
        if last-first>res+_EPS: reasons.append('annular_surface_not_flat_at_grid_resolution')
        if last+res<body['z']-_EPS: reasons.append('surface_candidate_is_above_body_center')
    if not reasons and top_faces:
        result['state']='candidate'
        reasons=['flat_annular_surface_candidate_only','ground_and_own_vehicle_attribution_unverified']
    result['reasons']=reasons
    return result


def _swept(a,b,envelope,identifier):
    margins=(envelope['xyMarginMeters'],envelope['xyMarginMeters'],envelope['zMarginMeters'])
    return dict(id=identifier,min=[min(a[k],b[k])-m for k,m in zip(_AXES,margins)],
        max=[max(a[k],b[k])+m for k,m in zip(_AXES,margins)])


def analyze_contact(grid,body_pose,envelope,target_pose):
    """Diagnose all contact and post-rise segments, never authorizing a rise.

    ``body_pose`` and ``target_pose`` are explicit vehicle-local NED xyz points.
    The fixed test rises are 0..3 m at .25 m spacing. Segment AABBs cover their
    entire continuous center line with the supplied envelope, not just endpoints.
    """
    body,target=_point(body_pose),_point(target_pose)
    if target['z']>=body['z']: raise ValueError('Target must be above the current body in NED')
    env=_envelope(envelope)
    res,shape,offset,low,high=_grid(grid)
    surface=_surface(grid,body,env,res,shape,offset,low,high)
    full_box=_swept(body,target,env,'contact-to-target')
    contact=dict(phase='contact_and_liftoff',startPose=body,targetPose=target,sweptBounds=full_box,
        result=query_aabb(grid,full_box),initialContactNotExcluded=True,executionEligible=False)
    if offset is not None:
        local_low=[a+b for a,b in zip(low,offset)];local_high=[a+b for a,b in zip(high,offset)]
        body_covered=all(local_low[i]<=body[axis]<=local_high[i] for i,axis in enumerate(_AXES))
    else: body_covered=False
    rows=[]
    for rise in _RISES:
        center=dict(body,z=body['z']-rise)
        swept=_swept(center,target,env,'airborne-rise-'+str(rise))
        result=query_aabb(grid,swept)
        gap_box=_swept(body,center,env,'contact-gap-'+str(rise))
        interval=surface.get('terrainSurfaceIntervalNed')
        lower=interval['min']-(center['z']+env['zMarginMeters']) if interval else None
        upper=interval['max']-(center['z']+env['zMarginMeters']) if interval else None
        rows.append(dict(phase='airborne_candidate',riseMeters=rise,centerPose=center,
            sweptBounds=swept,result=result,clearsSupportInterval=surface['state']=='candidate' and lower is not None and lower>_EPS,
            supportClearanceIntervalMeters=dict(min=lower,max=upper) if interval else None,
            overshootsTarget=center['z']<target['z'],
            omittedContactSegment=dict(startPose=body,endPose=center,sweptBounds=gap_box,
                result=query_aabb(grid,gap_box),unresolved=True),executionEligible=False))
    eligible=[row for row in rows if body_covered and row['clearsSupportInterval'] and not row['overshootsTarget'] and
        row['result']['status']=='free_sampled' and row['result']['coverageComplete']]
    suggestion=dict(state='unknown',minimumTestedRiseMeters=None,pose=None,result=None,
        contactPhaseGap=None,completeTakeoffPathVerified=False,executionEligible=False,
        reason='no_complete_sampled_airborne_candidate_with_surface_support')
    if eligible:
        first=eligible[0]
        suggestion.update(state='candidate',minimumTestedRiseMeters=first['riseMeters'],pose=first['centerPose'],
            result=first['result'],contactPhaseGap=first['omittedContactSegment'],
            reason='sampled_airborne_segment_only_contact_and_liftoff_remain_unverified')
    return dict(schemaVersion='1.0',scope='offline_contact_phase_diagnostic',executionEligible=False,
        acceptedAsCompletionEvidence=False,controlApplied=False,sourceGridCells=len(grid['cellValues']),
        occupiedCellsRetained=sum(grid['cellValues']),bodyInsideCoverage=body_covered,
        bodyPose=body,targetPose=target,envelope=env,supportCandidate=surface,contact=contact,
        airborneCandidates=rows,handoverSuggestion=suggestion,
        pathApproximation='continuous_swept_axis_aligned_envelope_overapproximation',
        unresolved=['ground_attribution','own_vehicle_collision','deployed_collision_envelope',
                    'motion_localization_bounds','contact_and_liftoff_dynamics'])
