"""Offline A1/B/A2 collision attribution for a paused simulation experiment.

A1 and A2 are the actor-collision-enabled observations; B is captured with
only the identified actor's collision disabled. The upper transaction must
prove the pause, real setter/readback and complete restoration. These arrays
alone cannot prove which command was applied. No occupancy is removed here.
"""
import copy
import hashlib
import json
import math

from .contact_geometry import _grid, _point, _envelope, _swept, analyze_contact
from .voxel_geometry import query_aabb

_AXES=('x','y','z')
_INDEX_LIMIT=4096
_BODY_REGISTRATION_ALLOWANCE=.01
_EPS=1e-9


def _finite(value):
    if type(value) not in (int,float):return False
    try:return math.isfinite(value) and abs(value)<=1000000
    except OverflowError:return False


def _request_digest(grid):
    _grid(grid)
    raw=json.dumps(grid['request'],sort_keys=True,separators=(',', ':'),
        ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(raw)>1024*1024:raise ValueError('Attribution request exceeds bound')
    return hashlib.sha256(raw).hexdigest()


def _indices(values):
    """Counts and hashes cover all indices; the JSON preview has a fixed cap."""
    return dict(count=len(values),indices=values[:_INDEX_LIMIT],
        indicesTruncated=len(values)>_INDEX_LIMIT,
        indicesSha256=hashlib.sha256(','.join(str(v) for v in values).encode('ascii')).hexdigest())


def _cell_bounds(grid,index):
    nx,ny,nz=(grid['dimensions'][axis] for axis in _AXES)
    j,remaining=divmod(index,nx*nz);k,i=divmod(remaining,nx)
    res=grid['request']['resolutionMeters'];coverage=grid['coverageGlobalNed']
    offset=grid['globalToVehicleNedTranslation']
    if offset is None:raise ValueError('Attribution requires a registered vehicle-local frame')
    lo=[coverage['min'][0]+i*res+offset[0],coverage['min'][1]+j*res+offset[1],
        coverage['max'][2]-(k+1)*res+offset[2]]
    return lo,[v+res for v in lo]


def _intersects_body(grid,index,body,radius):
    lo,hi=_cell_bounds(grid,index)
    distance_squared=sum(max(lo[i]-body[axis],0.,body[axis]-hi[i])**2
        for i,axis in enumerate(_AXES))
    return distance_squared<=(radius+_BODY_REGISTRATION_ALLOWANCE)**2+_EPS


def _hint(value,resolution):
    if value is None:return None
    if not isinstance(value,dict) or set(value)!={'min','max'}:
        raise ValueError('Support hint must be an explicit NED min/max interval')
    if (any(not _finite(v) for v in value.values()) or
        not 0<=value['max']-value['min']<=resolution+_EPS):
        raise ValueError('Invalid support hint interval')
    return dict(min=float(value['min']),max=float(value['max']))


def analyze_attribution(before_grid,excluded_grid,restored_grid,body_pose,
                        envelope_radius=.75,support_hint=None):
    """Classify a causal A1/B/A2 difference without constructing a cleared map.

    Inputs are the normal decoded grids with *identical* frozen requests,
    registration and lattice. Invalid schemas/lattices raise ValueError;
    unexplained occupancy changes return a blocked diagnostic. `body_pose` is
    vehicle-local NED metres. `support_hint` is optional min/max NED geometry,
    never a review flag or a substitute for B's measured annulus.
    """
    grids=(before_grid,excluded_grid,restored_grid)
    digests=[_request_digest(grid) for grid in grids]
    if len(set(digests))!=1 or any(
        grid['dimensions']!=before_grid['dimensions'] or
        grid['coverageGlobalNed']!=before_grid['coverageGlobalNed'] or
        grid['globalToVehicleNedTranslation']!=before_grid['globalToVehicleNedTranslation']
        for grid in grids[1:]):
        raise ValueError('Attribution requires identical frozen requests, frames and lattices')
    if before_grid['globalToVehicleNedTranslation'] is None:
        raise ValueError('Attribution requires registered vehicle-local NED coordinates')
    body=_point(body_pose)
    if (not _finite(envelope_radius) or
        not 0<envelope_radius<=2):
        raise ValueError('Attribution body sphere radius must be finite, positive and at most 2m')
    radius=float(envelope_radius)
    hint=_hint(support_hint,before_grid['request']['resolutionMeters'])
    a,b,c=(grid['cellValues'] for grid in grids)
    restore_changed=[];new_in_b=[];removed=[];outside=[];world_within_body=[]
    for index,(enabled,disabled,restored) in enumerate(zip(a,b,c)):
        if enabled!=restored:restore_changed.append(index)
        if disabled and not enabled:new_in_b.append(index)
        if enabled and not disabled:
            removed.append(index)
            if not _intersects_body(before_grid,index,body,radius):outside.append(index)
        if disabled and _intersects_body(excluded_grid,index,body,radius):world_within_body.append(index)
    reasons=[]
    if restore_changed:reasons.append('enabled_state_not_bitwise_restored')
    if new_in_b:reasons.append('excluded_observation_added_occupied_cells')
    if outside:reasons.append('removed_cells_outside_registered_body_sphere')
    if not removed:reasons.append('no_actor_collision_dependency_observed')
    env=dict(bodyRadiusMeters=radius,localizationXYMeters=.5,localizationZMeters=.3,
        safetyMeters=.25,reviewState='provisional')
    normalized=_envelope(env)
    target=dict(body,z=body['z']-3.)
    background=analyze_contact(excluded_grid,body,env,target)
    surface=background['supportCandidate']
    interval=surface['terrainSurfaceIntervalNed']
    initial_box=_swept(body,body,normalized,'background-initial')
    corridor_box=_swept(body,target,normalized,'background-complete-vertical-corridor')
    initial=query_aabb(excluded_grid,initial_box)
    corridor=query_aabb(excluded_grid,corridor_box)
    if not initial['coverageComplete'] or not corridor['coverageComplete']:
        reasons.append('background_full_envelope_or_corridor_not_covered')
    if surface['state']!='candidate':reasons.append('background_support_surface_not_supported')
    if hint is not None and (interval is None or
        any(abs(hint[k]-interval[k])>_EPS for k in ('min','max'))):
        reasons.append('support_hint_differs_from_counterfactual_background')
    above=None;clearance=None
    if interval is not None:
        clipped=copy.deepcopy(corridor_box)
        # A thin diagnostic separation avoids treating a closed voxel face as
        # empty. The complete un-clipped initial/corridor queries stay above.
        clipped['max'][2]=min(clipped['max'][2],interval['min']-1e-6)
        clipped['id']='background-above-support-plane-only'
        if all(x<y for x,y in zip(clipped['min'],clipped['max'])):
            above=dict(bounds=clipped,result=query_aabb(excluded_grid,clipped),
                initialGroundContactSegmentIncluded=False,
                scope='above_support_plane_only_not_a_complete_takeoff_check')
        clearance=dict(groundIntervalNed=copy.deepcopy(interval),
            initialPhysicalSphereBottomNed=body['z']+radius,
            initialConservativeEnvelopeBottomNed=body['z']+normalized['zMarginMeters'],
            minimumEnvelopeRiseToPlaneMeters=max(0.,body['z']+normalized['zMarginMeters']-interval['min']),
            equalityStillTouches=True,
            firstTestedAirborneRiseMeters=background['handoverSuggestion']['minimumTestedRiseMeters'],
            completeTakeoffPathVerified=False)
    if above is None or above['result']['status']!='free_sampled' or not above['result']['coverageComplete']:
        reasons.append('background_above_support_plane_not_fully_clear_sampled')
    if background['handoverSuggestion']['state']!='candidate':
        reasons.append('background_airborne_remainder_not_supported')
    reasons=sorted(set(reasons))
    return dict(schemaVersion='1.0',scope='paused_actor_collision_counterfactual_geometry',
        state='simulation_review_candidate' if not reasons else 'blocked',
        simulationScopedReviewReady=not reasons,blockingReasons=reasons,
        requestSha256=digests[0],sourceGridCells=len(a),
        rawGridDigests=[hashlib.sha256(values).hexdigest() for values in (a,b,c)],
        occupiedCellsRetained=dict(before=sum(a),excluded=sum(b),restored=sum(c)),
        beforeEqualsRestored=not restore_changed,excludedIsSubset=not new_in_b,
        restoredChangedCells=_indices(restore_changed),excludedNewOccupiedCells=_indices(new_in_b),
        selfOnlyDifference=_indices(removed),outsideBodyDifference=_indices(outside),
        backgroundWorldWithinBodyEnvelope=_indices(world_within_body),
        bodyMask=dict(kind='closed_cell_AABB_intersects_body_sphere',radiusMeters=radius,
            registrationAllowanceMeters=_BODY_REGISTRATION_ALLOWANCE,poseVehicleLocalNed=body,
            operation='difference_validation_only; background cells are never masked'),
        backgroundGroundCandidate=copy.deepcopy(surface),
        backgroundInitial=dict(bounds=initial_box,result=initial),
        backgroundFullCorridor=dict(bounds=corridor_box,result=corridor),
        backgroundAboveSupportPlane=above,supportPlaneClearance=clearance,
        backgroundContactAnalysis=background,
        rawCollisionResultsRewritten=False,groundObjectIdentityVerified=False,
        executionEligible=False,acceptedAsCompletionEvidence=False,controlApplied=False,
        limitations=['The upper transaction must prove pause ownership, real collision setter/readback and restoration before using this result.',
            'Removed cells depend on the excluded actor only under that verified transaction; an AABB alone is not attribution.',
            'B retains world occupancy even inside the body envelope, including mixed ground/self cells.',
            'A surface interval is a simulation geometry candidate; it does not register home, physical ground or a flight permit.',
            'The plane-clipped diagnostic omits ground contact and never replaces the complete original corridor result.'])
