"""Immutable geometry review for one fixed airborne out-and-back experiment.

The B world grid is used without masking ground or other occupied cells. Every
leg includes the body, localization, safety and tracking margins throughout the
registered altitude band. This is neither a flight token nor a city-region edit.
"""
import copy
import os
from pathlib import Path
import re

from .base_admission import (load_profile as load_base_profile, _canonical,
                             _hash, _json, _reference, _time)
from .regions import check_path, load_region, point, region_digest
from .vertical_preflight import _read, _same, _scene
from .voxel_geometry import decode_binvox, query_aabb


SCOPE = 'native_horizontal_out_and_back_trial_only'
RULES_VERSION = 'horizontal-admission-r1'
_BASE = re.compile(r'admission-[a-f0-9]{32}')
_PROFILE = re.compile(r'horizontal-[a-f0-9]{32}')
_COLLISION = re.compile(r'collision-[a-f0-9]{32}')
_SHA = re.compile(r'[a-f0-9]{64}')
_AXES = ('x', 'y', 'z')
_ENVELOPE = dict(bodyRadiusMeters=.75, localizationXYMeters=.5,
                 localizationZMeters=.3, safetyMeters=.25, reviewState='reviewed')
_TRACKING_XY = .15
_MIN_RISE = 2.6
_MAX_RISE = 3.
_TARGET_RISE = 2.8
_OFFSET_X = .4


def profile_root(workspace):
    workspace = Path(workspace).resolve()
    root = (workspace/'research/mainline_20261020/assets/horizontal_admissions').resolve()
    root.relative_to(workspace)
    return root


def _source(workspace, base_id, sha):
    _reference(dict(id=base_id, artifactSha256=sha), _BASE)
    base = load_base_profile(workspace, base_id, sha)
    if (not isinstance(base, dict) or base.get('id') != base_id or
            base.get('scope') != 'native_vertical_trial_only' or
            base.get('state') != 'simulation_trial_reviewed' or
            any(base.get(k) is not False for k in
                ('executionEligible', 'acceptedAsCompletionEvidence', 'controlApplied'))):
        raise ValueError('A verified simulation-only base admission is required')
    if type(base.get('validitySeconds')) is not int or base['validitySeconds'] != 60:
        raise ValueError('The source observation keeps its sixty-second validity')
    _time(base.get('observedAt'))
    point(base.get('origin'))
    if (_scene(base.get('sceneProcessIdentity')) is None or
            not isinstance(base.get('settingsSha256'), str) or
            not _SHA.fullmatch(base['settingsSha256']) or
            base.get('homeFrame', {}).get('frame') != 'vehicle_local_ned'):
        raise ValueError('Registered scene, settings and vehicle-local frame required')
    envelope = base.get('envelope', {})
    if not isinstance(envelope, dict) or not _same({key: envelope.get(key) for key in _ENVELOPE}, _ENVELOPE):
        raise ValueError('Only the fixed reviewed body/localization envelope is supported')
    world = base.get('worldGrid', {})
    if not isinstance(world, dict):raise ValueError('A structured world-grid reference is required')
    collision_id, _ = _reference(base.get('sourceCollision'), _COLLISION)
    request = world.get('request')
    registration = request.get('frameRegistration', {}) if isinstance(request, dict) else {}
    if (not isinstance(request, dict) or world.get('file') != 'B.binvox' or world.get('sourceCollisionId') != collision_id or
            not isinstance(world.get('sha256'), str) or not _SHA.fullmatch(world['sha256']) or
            world.get('requestSha256') != _hash(_canonical(request)) or
            request.get('frame') != 'airsim_global_ned' or
            registration.get('state') != 'verified' or
            registration.get('sameActorConfirmed') is not True or
            registration.get('stationaryVerified') is not True or
            registration.get('actorName') != 'SimpleFlight'):
        raise ValueError('The exact B snapshot and registered frame are required')
    root = (workspace/'research/mainline_20261020/runtime_data/collision_probes').resolve()
    root.relative_to(workspace)
    raw = _read(root/collision_id/'B.binvox', root)
    if _hash(raw) != world['sha256']:
        raise ValueError('B world snapshot SHA256 mismatch')
    grid = decode_binvox(raw, request)
    if (len(grid['cellValues']) != world.get('cells') or
            sum(grid['cellValues']) != world.get('occupiedCells') or
            grid.get('globalToVehicleNedTranslation') is None):
        raise ValueError('The B world grid size, occupancy or registration differs')
    return base, grid


def _swept_bounds(start, end, origin, envelope):
    """Closed, conservative swept AABB; altitude-band ends include all Z error."""
    a, b = point(start), point(end)
    xy = envelope['bodyRadiusMeters'] + envelope['localizationXYMeters'] + envelope['safetyMeters'] + _TRACKING_XY
    z = envelope['bodyRadiusMeters'] + envelope['localizationZMeters'] + envelope['safetyMeters']
    return dict(min=[min(a[0], b[0])-xy, min(a[1], b[1])-xy, origin['z']-_MAX_RISE-z],
                max=[max(a[0], b[0])+xy, max(a[1], b[1])+xy, origin['z']-_MIN_RISE+z])


def build_profile(workspace, base_profile_id, base_sha256):
    """Compile a fixed +X 0.4m route from exact archived provenance; no RPC."""
    workspace = Path(workspace).resolve()
    base, grid = _source(workspace, base_profile_id, base_sha256)
    registered = load_region(workspace, 'city_spawn_low_candidate_v1')
    reference = dict(id=base_profile_id, artifactSha256=base_sha256)
    origin = copy.deepcopy(base['origin'])
    start = dict(origin, z=origin['z']-_TARGET_RISE)
    target = dict(start, x=start['x']+_OFFSET_X)
    route = [start, target, copy.deepcopy(start)]
    segments = []
    for index, (a, b) in enumerate(zip(route, route[1:])):
        bounds = dict(_swept_bounds(a, b, origin, _ENVELOPE), id='horizontal-leg-'+str(index))
        result = query_aabb(grid, bounds, frame='vehicle_local_ned')
        if result['status'] != 'free_sampled' or result['coverageComplete'] is not True:
            raise ValueError('Fixed horizontal swept corridor is blocked or incompletely sampled: leg '+str(index))
        for group in ('obstacleVolumes', 'noEntryVolumes', 'unknownVolumes'):
            for volume in registered[group]:
                if all(bounds['max'][i] >= volume['min'][i] and bounds['min'][i] <= volume['max'][i] for i in range(3)):
                    raise ValueError('Fixed swept corridor intersects an explicit registered restriction: '+group)
        segments.append(dict(index=index, start=copy.deepcopy(a), end=copy.deepcopy(b),
                             bounds=bounds, result=result, fullSegmentChecked=True))
    combined = dict(id='horizontal-complete-airborne-world-volume',
        min=[min(s['bounds']['min'][i] for s in segments) for i in range(3)],
        max=[max(s['bounds']['max'][i] for s in segments) for i in range(3)])
    complete = query_aabb(grid, combined, frame='vehicle_local_ned')
    if complete['status'] != 'free_sampled' or complete['coverageComplete'] is not True:
        raise ValueError('Combined horizontal world corridor is blocked or unknown')
    region_id = 'horizontal-region-'+_hash(_canonical(reference))[:32]
    region = dict(schemaVersion='1.0', id=region_id, label='Reviewed local airborne out-and-back simulation',
        sceneVersion='scene-'+_hash(_canonical(base['sceneProcessIdentity']))[:16],
        mapVersion='B-grid-'+base['worldGrid']['sha256'][:16], frame='airsim_ned', units='meters',
        coordinateReference='vehicle_local_ned', checkerFrameToken='airsim_ned',
        frameRegistration=copy.deepcopy(base['homeFrame']['registration']), unlistedSpace='unknown',
        bounds={key: copy.deepcopy(combined[key]) for key in ('min', 'max')},
        freeVolumes=[dict(id='reviewed-airborne-world-box', **{key: copy.deepcopy(combined[key]) for key in ('min', 'max')})],
        obstacleVolumes=copy.deepcopy(registered['obstacleVolumes']),
        noEntryVolumes=copy.deepcopy(registered['noEntryVolumes']),
        unknownVolumes=copy.deepcopy(registered['unknownVolumes']), envelope=copy.deepcopy(_ENVELOPE),
        review=dict(state='reviewed', scope=SCOPE, evidenceRefs=[reference, copy.deepcopy(base['sourceCollision'])]),
        scope=SCOPE, homeGroundIncluded=False, cityExplorationAllowed=False,
        executionEligible=False, acceptedAsCompletionEvidence=False)
    path = check_path(region, route, frame='airsim_ned')
    if path['geometryState'] != 'clear':
        raise ValueError('The fixed reference-region whole-path diagnostic is not clear')
    path.update(coordinateReference='vehicle_local_ned',
                worldGridSweptVolumeVerified=True, flightAuthorityGranted=False)
    profile = dict(schemaVersion='1.0', profileRulesVersion=RULES_VERSION, scope=SCOPE,
        state='simulation_horizontal_trial_reviewed', frame='vehicle_local_ned', units='meters',
        observedAt=base['observedAt'], validitySeconds=base['validitySeconds'],
        publicationRefreshesObservation=False, sourceBaseAdmission=reference,
        sourceCollision=copy.deepcopy(base['sourceCollision']), sourceWorldGrid=copy.deepcopy(base['worldGrid']),
        sourceRegisteredRegionDigest=region_digest(registered),
        sourceLiftoff=copy.deepcopy(base['sourceLiftoff']), sourceEnvelope=copy.deepcopy(base['sourceEnvelope']),
        sceneProcessIdentity=copy.deepcopy(base['sceneProcessIdentity']), settingsSha256=base['settingsSha256'],
        actorPath=base['actorPath'], origin=origin, homeFrame=copy.deepcopy(base['homeFrame']),
        envelope=copy.deepcopy(_ENVELOPE), onlineBounds=copy.deepcopy(base['onlineBounds']),
        airborneRoute=route, nominalRiseMeters=_TARGET_RISE, horizontalOffsetMeters=_OFFSET_X,
        routeAxis='vehicle_local_ned_positive_x_not_body_forward',
        deviationBounds=dict(maxCrossTrackXYMeters=_TRACKING_XY, minRiseMeters=_MIN_RISE, maxRiseMeters=_MAX_RISE),
        sweptMarginsMeters=dict(x=1.65, y=1.65, z=1.3),
        sweptVoxelQueries=segments, completeSweptVolume=dict(bounds=combined, result=complete),
        rawWorldOccupiedCellsRetained=sum(grid['cellValues']), rawOccupancyMasked=False,
        referenceRegion=region, referenceRegionDigest=region_digest(region), pathCheck=path,
        requiresFreshLiveContext=True, requiresSingleController=True, requiresOnlineTrajectoryMonitor=True,
        initialGroundAndLiftoffScope='separate_verified_base_admission_required',
        originalRegionModified=False, generalFlightEnabled=False,
        executionEligible=False, acceptedAsCompletionEvidence=False, taskCompletion=False,
        missionSuccess='unknown', controlApplied=False, flightControlApplied=False,
        limitations=['Only the fixed +X 0.4m airborne route and return in this scene generation.',
            'Raw B occupancy is unchanged; closed swept-AABB sampling is conservative and finite.',
            'The reference region excludes ground and is not inserted into the city region registry.',
            'Fresh admission, tracking, stop, native ground and API-release checks remain mandatory.'])
    profile['id'] = 'horizontal-'+_hash(_canonical(profile))[:32]
    return profile


def publish_profile(workspace, profile):
    if not isinstance(profile, dict):raise ValueError('An independently verified horizontal profile is required')
    base_id, base_sha = _reference(profile.get('sourceBaseAdmission'), _BASE)
    rebuilt = build_profile(workspace, base_id, base_sha)
    if not _same(profile, rebuilt):raise ValueError('Horizontal profile differs from independently rebuilt geometry')
    raw = _canonical(rebuilt);root = profile_root(workspace);folder = root/rebuilt['id']
    folder.resolve().relative_to(root);folder.mkdir(parents=True, exist_ok=True)
    path = folder/'profile.json';path.resolve().relative_to(root)
    try:
        with path.open('xb') as stream:stream.write(raw);stream.flush();os.fsync(stream.fileno())
    except FileExistsError:
        if _read(path, root) != raw:raise ValueError('Immutable horizontal profile already differs')
    return dict(id=rebuilt['id'], artifactSha256=_hash(raw), observedAt=rebuilt['observedAt'],
                validitySeconds=rebuilt['validitySeconds'], scope=SCOPE)


def load_profile(workspace, profile_id, sha):
    _reference(dict(id=profile_id, artifactSha256=sha), _PROFILE)
    root = profile_root(workspace)
    raw = _read(root/profile_id/'profile.json', root)
    if _hash(raw) != sha:raise ValueError('Horizontal profile SHA256 mismatch')
    profile = _json(raw)
    if not isinstance(profile, dict) or profile.get('id') != profile_id or profile.get('scope') != SCOPE:
        raise ValueError('Horizontal profile identity or scope differs')
    base_id, base_sha = _reference(profile.get('sourceBaseAdmission'), _BASE)
    rebuilt = build_profile(workspace, base_id, base_sha)
    if not _same(profile, rebuilt):raise ValueError('Horizontal profile differs from independently rebuilt geometry')
    return profile
