"""Immutable, short-lived geometry admission for one native simulation trial.

This compiler only reads archives.  Its output is not a motion permission, a
completed takeoff check, an inspection region, or a hardware safety review.
The executor still has to compare fresh state and the independent position
reference, own the control lease, and monitor the complete physical motion.
"""
import copy
import datetime
import hashlib
import json
import math
from pathlib import Path
import re
import os

from .attribution_geometry import analyze_attribution, _cell_bounds
from .camera_geometry import compare_poses
from .voxel_geometry import decode_binvox, query_aabb
from .vertical_preflight import load_liftoff_evidence, _same, _read


SCOPE = 'native_vertical_trial_only'
RULES_VERSION = 'base-admission-r1'
_COLLISION = re.compile(r'collision-[a-f0-9]{32}')
_PROFILE = re.compile(r'admission-[a-f0-9]{32}')
_SHA = re.compile(r'[a-f0-9]{64}')
_FILES = {'A1.binvox', 'B.binvox', 'A2.binvox', 'state.json',
          'journal.jsonl', 'submission.json'}


def _canonical(value):
    return json.dumps(value, ensure_ascii=False, allow_nan=False, sort_keys=True,
                      separators=(',', ':')).encode('utf-8')


def _hash(raw):
    return hashlib.sha256(raw).hexdigest()


def _json(raw):
    def pairs(items):
        result = {}
        for key, value in items:
            if key in result:
                raise ValueError('Duplicate JSON field: ' + key)
            result[key] = value
        return result
    def invalid(value):
        raise ValueError('Nonfinite JSON value: ' + value)
    return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs, parse_constant=invalid)


def _time(value):
    if not isinstance(value, str) or not 1 <= len(value) <= 64:
        raise ValueError('Explicit UTC observation timestamp required')
    try:
        result = datetime.datetime.fromisoformat(value.replace('Z', '+00:00'))
        if result.tzinfo is None or result.utcoffset() != datetime.timedelta(0):
            raise ValueError('Timestamp must include UTC offset')
        return result
    except (ValueError, OverflowError):
        raise ValueError('Invalid UTC observation timestamp')


def _reference(value, pattern):
    if (not isinstance(value, dict) or not isinstance(value.get('id'), str) or
            not pattern.fullmatch(value['id']) or
            not isinstance(value.get('artifactSha256'), str) or
            not _SHA.fullmatch(value['artifactSha256'])):
        raise ValueError('Explicit immutable source id and SHA256 required')
    return value['id'], value['artifactSha256']


def profile_root(workspace):
    workspace = Path(workspace).resolve()
    root = (workspace / 'research/mainline_20261020/assets/base_admissions').resolve()
    root.relative_to(workspace)
    return root


def _archive(workspace, collision_id, sha):
    _reference(dict(id=collision_id, artifactSha256=sha), _COLLISION)
    workspace = Path(workspace).resolve()
    root = (workspace / 'research/mainline_20261020/runtime_data/collision_probes').resolve()
    root.relative_to(workspace)
    folder = root / collision_id
    raw = _read(folder / 'dossier.json', root)
    if _hash(raw) != sha:
        raise ValueError('Collision dossier SHA256 mismatch')
    dossier = _json(raw)
    if (not isinstance(dossier, dict) or dossier.get('schemaVersion') != '1.0' or
            dossier.get('id') != collision_id or
            dossier.get('scope') != 'restored_paused_actor_collision_attribution' or
            dossier.get('simulationStateApplied') is not True or
            dossier.get('controlApplied') is not True or
            dossier.get('flightControlApplied') is not False or
            dossier.get('executionEligible') is not False or
            dossier.get('acceptedAsCompletionEvidence') is not False):
        raise ValueError('Collision source scope or state-mutation provenance invalid')
    entries = dossier.get('artifacts')
    if (not isinstance(entries, list) or len(entries) != len(_FILES) or
            any(not isinstance(e, dict) or not isinstance(e.get('file'), str) for e in entries) or
            {e['file'] for e in entries} != _FILES):
        raise ValueError('Exact collision artifact set required')
    blobs = {}
    for entry in entries:
        raw = _read(folder / entry['file'], folder)
        if (type(entry.get('bytes')) is not int or entry['bytes'] != len(raw) or
                entry.get('sha256') != _hash(raw)):
            raise ValueError('Collision artifact byte/hash mismatch: ' + entry['file'])
        blobs[entry['file']] = raw
    if (not isinstance(dossier.get('job'), dict) or not isinstance(dossier.get('submission'), dict) or
            not _same(_json(blobs['state.json']), dossier.get('job')) or
            not _same(_json(blobs['submission.json']), dossier.get('submission'))):
        raise ValueError('Collision dossier and worker sidecars disagree')
    return dossier, blobs, folder


def _journal(dossier, blobs, folder):
    """Prove ordered pause/A1/off/readback/B/on/readback/A2/restore receipts."""
    job = dossier['job']; spec = job.get('spec', {})
    if (not isinstance(spec, dict) or job.get('schemaVersion') != '1.0' or job.get('jobId') != dossier['id'] or
            spec.get('jobId') != dossier['id'] or job.get('state') != 'succeeded' or
            job.get('quarantined') is not False or job.get('reason') is not None or
            job.get('restorationVerified') is not True or job.get('recoveryOnly') is not False or
            type(job.get('simulationStateWrites')) is not int or job['simulationStateWrites'] != 4 or
            type(job.get('voxelRequests')) is not int or job['voxelRequests'] != 3 or
            job.get('pauseMayHaveChanged') is not True or job.get('collisionMayHaveChanged') is not True or
            spec.get('originalPause') is not False or spec.get('originalCollision') is not True or
            Path(spec.get('outputFolder', '')).resolve() != folder.resolve()):
        raise ValueError('Worker completion, output path or restoration not verified')
    actor = spec.get('actorPath')
    if not isinstance(actor, str) or not re.fullmatch(
            r'/Game/[A-Za-z0-9_/]+\.[A-Za-z0-9_]+:PersistentLevel\.SimpleFlight', actor):
        raise ValueError('Explicit native SimpleFlight level actor path required')
    request = spec.get('request')
    records = [_json(line) for line in blobs['journal.jsonl'].splitlines() if line.strip()]
    if len(records) != 32 or any(not isinstance(r, dict) for r in records):
        raise ValueError('Complete ordered worker journal required')
    previous = -math.inf
    previous_at = None
    for row in records:
        stamp = row.get('monotonic'); at = _time(row.get('at'))
        if (row.get('jobId') != dossier['id'] or type(stamp) not in (int, float) or
                not math.isfinite(stamp) or stamp < previous or
                (previous_at is not None and at < previous_at)):
            raise ValueError('Worker journal identity or order invalid')
        previous = stamp; previous_at = at
    if (records[0].get('event') != 'job_started' or records[0].get('state') != 'preflight' or
            records[-1].get('event') != 'job_finished' or records[-1].get('state') != 'succeeded' or
            records[-1].get('restorationVerified') is not True or
            not _time(records[-2]['at']) <= _time(job.get('updatedAt')) <= previous_at or
            _time(dossier.get('recordedAt')) < previous_at):
        raise ValueError('Worker journal lacks final restoration confirmation')
    pause = lambda value: dict(rpcReturned=True, operation='simPause', paused=value)
    setter = lambda value: dict(rpcReturned=True,
        command='ke ' + actor + ' SetActorEnableCollision ' + str(value).lower(),
        propertyReadbackStillRequired=True)
    capture = lambda name: dict(rpcReturned=True, bytes=len(blobs[name]), sha256=_hash(blobs[name]))
    steps = [
        ('check_initial_pause', 'is_paused', [], False),
        ('check_initial_collision', 'collision_enabled', [actor], True),
        ('pause', 'pause', [True], pause(True)),
        ('verify_pause', 'is_paused', [], True),
        ('capture_a1', 'capture_voxel', [request, str(folder / 'A1.binvox')], capture('A1.binvox')),
        ('disable_collision', 'set_actor_collision', [actor, False], setter(False)),
        ('verify_disabled', 'collision_enabled', [actor], False),
        ('capture_b', 'capture_voxel', [request, str(folder / 'B.binvox')], capture('B.binvox')),
        ('restore_collision', 'set_actor_collision', [actor, True], setter(True)),
        ('verify_collision', 'collision_enabled', [actor], True),
        ('capture_a2', 'capture_voxel', [request, str(folder / 'A2.binvox')], capture('A2.binvox')),
        ('final_collision_check', 'collision_enabled', [actor], True),
        ('unpause', 'collision_enabled', [actor], True),
        ('unpause', 'pause', [False], pause(False)),
        ('verify_unpaused', 'is_paused', [], False),
    ]
    if len(records) != 2 + 2 * len(steps):
        raise ValueError('Unexpected worker journal operation count')
    for number, (state, operation, args, receipt) in enumerate(steps):
        intent, returned = records[1 + 2*number:3 + 2*number]
        if (intent.get('event') != 'intent' or returned.get('event') != 'returned' or
                intent.get('state') != state or returned.get('state') != state or
                intent.get('operation') != operation or returned.get('operation') != operation or
                not _same(intent.get('args'), args) or not _same(returned.get('receipt'), receipt)):
            raise ValueError('Native worker journal intent/readback mismatch: ' + state)
    return records[16]['at']  # B returned; publishing cannot refresh this age.


def build_profile(workspace, collision_id, sha):
    """Rebuild an exact archived attribution and its full immutable parent chain."""
    dossier, blobs, folder = _archive(workspace, collision_id, sha)
    observed_at = _journal(dossier, blobs, folder)
    submission = dossier['submission']; spec = dossier['job']['spec']
    if (submission.get('simulationStateApplied') is not True or
            submission.get('flightControlApplied') is not False or
            submission.get('executionEligible') is not False):
        raise ValueError('Submission must disclose simulation state mutations')
    reference = submission.get('sourceEvidence')
    eid, esha = _reference(reference, re.compile(r'liftoff-[a-f0-9]{32}'))
    source = load_liftoff_evidence(workspace, eid, esha)
    liftoff = source['dossier']; envelope = source['sourceEnvelope']
    if (reference.get('scope') != liftoff.get('scope') or reference.get('executionEligible') is not False or
            reference.get('recordedAt') != liftoff.get('recordedAt') or
            not _same(submission.get('sourceEnvelope'), liftoff.get('sourceEnvelope')) or
            not _same(spec.get('sceneProcessIdentity'), submission.get('sceneProcessIdentity')) or
            not _same(spec.get('sceneProcessIdentity'), liftoff.get('sceneProcessIdentity')) or
            not _same(spec.get('sceneProcessIdentity'), envelope.get('sceneProcessIdentity')) or
            spec.get('actorPath') != envelope.get('actorPath') or
            spec.get('actorPath') != source['sourceEnvelopeArtifacts']['components.json'].get('actorPath') or
            not _same(spec.get('request'), liftoff.get('probe', {}).get('request'))):
        raise ValueError('Collision source parent, scene generation or frozen request differs')
    request = spec['request']; body = submission.get('bodyPose')
    if (not isinstance(body, dict) or not _same(body.get('pose'), dossier['job'].get('origin')) or
            not compare_poses(body, liftoff['probe']['bodyAfter'], .01, .2)['matches']):
        raise ValueError('Collision origin differs from frozen source body pose')
    registration = request.get('frameRegistration', {})
    if (registration.get('state') != 'verified' or
            registration.get('sameActorConfirmed') is not True or
            registration.get('stationaryVerified') is not True or
            registration.get('actorName') != 'SimpleFlight' or
            registration.get('vehicleName', 'SimpleFlight') != 'SimpleFlight'):
        raise ValueError('Verified SimpleFlight global/local registration required')
    grids = [decode_binvox(blobs[name], request) for name in ('A1.binvox', 'B.binvox', 'A2.binvox')]
    rebuilt = analyze_attribution(grids[0], grids[1], grids[2], body['pose'], .75)
    if not _same(rebuilt, dossier.get('analysis')):
        raise ValueError('Attribution analysis differs from independent raw-grid recomputation')
    if (rebuilt.get('simulationScopedReviewReady') is not True or
            rebuilt.get('beforeEqualsRestored') is not True or rebuilt.get('excludedIsSubset') is not True or
            rebuilt['selfOnlyDifference']['count'] <= 0 or rebuilt['outsideBodyDifference']['count'] != 0 or
            rebuilt['backgroundAboveSupportPlane']['result'].get('status') != 'free_sampled' or
            rebuilt['backgroundAboveSupportPlane']['result'].get('coverageComplete') is not True):
        raise ValueError('Simulation-only attribution review is blocked')
    grid = grids[1]
    interval = rebuilt['supportPlaneClearance']['groundIntervalNed']
    # NED z increases downward. Only actual occupied B cells entirely on or
    # below the measured top interval may be interpreted as ground support.
    indices = [i for i, value in enumerate(grid['cellValues']) if value and
               _cell_bounds(grid, i)[0][2] >= interval['min'] - 1e-9]
    if not indices:
        raise ValueError('Measured world grid has no ground-support cells')
    trial_bounds = copy.deepcopy(rebuilt['backgroundFullCorridor']['bounds'])
    trial_bounds['id'] = 'native-trial-full-corridor-with-drift-and-settling'
    for axis in (0, 1):
        trial_bounds['min'][axis] -= .2
        trial_bounds['max'][axis] += .2
    trial_bounds['max'][2] += .05
    full_clearance = query_aabb(grid, trial_bounds)
    if full_clearance['coverageComplete'] is not True:
        raise ValueError('Simulation trial full corridor coverage is incomplete')
    ground_set = set(indices)
    full_occupied = []
    for index, value in enumerate(grid['cellValues']):
        if not value:
            continue
        low, high = _cell_bounds(grid, index)
        if all(high[axis] >= trial_bounds['min'][axis] and low[axis] <= trial_bounds['max'][axis]
               for axis in range(3)):
            full_occupied.append(index)
    if (full_clearance['occupiedIntersectionCount'] != len(full_occupied) or
            any(index not in ground_set for index in full_occupied)):
        raise ValueError('Simulation trial full corridor includes non-ground world occupancy')
    airborne_bounds = copy.deepcopy(trial_bounds)
    airborne_bounds['id'] = 'native-trial-airborne-with-horizontal-drift'
    airborne_bounds['max'][2] = interval['min'] - 1e-6
    trial_clearance = query_aabb(grid, airborne_bounds)
    if trial_clearance['status'] != 'free_sampled' or trial_clearance['coverageComplete'] is not True:
        raise ValueError('Simulation trial drift-expanded world corridor is blocked or unknown')
    profile = dict(schemaVersion='1.0', profileRulesVersion=RULES_VERSION, scope=SCOPE,
        state='simulation_trial_reviewed', observedAt=observed_at, validitySeconds=60,
        sourceRecordedAt=dossier['recordedAt'],
        sourceCollision=dict(id=collision_id, artifactSha256=sha,
            scope=dossier['scope'], simulationStateApplied=True, controlApplied=True,
            flightControlApplied=False, artifacts=copy.deepcopy(dossier['artifacts'])),
        sourceLiftoff=copy.deepcopy(reference), sourceEnvelope=copy.deepcopy(submission['sourceEnvelope']),
        sourceEnvelopeCandidate=copy.deepcopy(source['sourceEnvelopeArtifacts']['candidate_profile.json']),
        sourceAssets=copy.deepcopy(source['sourceEnvelopeArtifacts']['assets.json']),
        sourcePrerequisites=copy.deepcopy(source['analysis'].get('missingPrerequisites', [])),
        sceneProcessIdentity=copy.deepcopy(spec['sceneProcessIdentity']), actorPath=spec['actorPath'],
        settingsSha256=liftoff['probe']['settingsSha256'],
        origin=copy.deepcopy(body['pose']), homeFrame=dict(frame='vehicle_local_ned',
            bodyPose=copy.deepcopy(body), sourceBodyPose=copy.deepcopy(liftoff['probe']['bodyAfter']),
            sourcePoseToleranceMeters=.01, sourceOrientationToleranceDegrees=.2,
            registration=copy.deepcopy(registration),
            registrationSha256=_hash(_canonical(registration))),
        worldGrid=dict(sourceCollisionId=collision_id, file='B.binvox',
            sha256=_hash(blobs['B.binvox']), request=copy.deepcopy(request),
            requestSha256=rebuilt['requestSha256'], cells=len(grid['cellValues']),
            rawGridDigest=rebuilt['rawGridDigests'][1], occupiedCells=sum(grid['cellValues'])),
        trialWorldClearance=dict(scope='airborne_above_support_plane_only',
            bounds=airborne_bounds, result=trial_clearance, horizontalDriftExpansionMeters=.2,
            initialGroundContactSegmentIncluded=False, completeTakeoffPathVerified=False),
        trialBounds=trial_bounds,
        trialAnalysis=dict(scope='full_native_trial_world_B_with_ground_interpretation',
            fullRawResult=full_clearance, rawCollisionResultsRewritten=False,
            occupiedIntersectionIndices=full_occupied,
            occupiedIntersectionGroundInterpretationOnly=True,
            airborneBounds=airborne_bounds, airborneResult=trial_clearance,
            completeTakeoffPathVerified=False),
        groundSupport=dict(scope='simulation_world_B_ground_interpretation_only',
            reviewState='reviewed_for_simulation_trial', normalNed=[0., 0., -1.],
            groundTopIntervalNed=copy.deepcopy(interval), cellIndices=indices,
            cellIndicesSha256=_hash(','.join(map(str, indices)).encode('ascii')),
            currentContactVerified=False, groundObjectIdentityVerified=False,
            rawCollisionResultsRewritten=False, completeTakeoffPathVerified=False),
        envelope=dict(bodyRadiusMeters=.75, localizationXYMeters=.5,
            localizationZMeters=.3, safetyMeters=.25, reviewState='reviewed',
            reviewScope=SCOPE, measuredLocalizationAccuracyClaimed=False),
        onlineBounds=dict(reference='simGetVehiclePose_vehicle_local_ned',
            frame='vehicle_local_ned',
            maxXYDifferenceMeters=.5, maxZDifferenceMeters=.3,
            maxSampleAgeSeconds=.5, maxPairSkewSeconds=.1,
            statisticalAccuracyClaimed=False),
        verticalGuardLimits=dict(reviewState='reviewed', landingAllowed=True,
            riseMeters=3., maxHorizontalDriftMeters=.2, maxSpeedMetersPerSecond=3.,
            maxTiltDegrees=15., heartbeatTtlSeconds=3., maxTelemetryAgeSeconds=.5,
            settleSeconds=1., stationarySpeedMetersPerSecond=.05,
            maxDescentMeters=.05, targetToleranceMeters=.2),
        continuation=dict(scope='native_inplace_vertical_simulation_trial_only',
            origin=copy.deepcopy(body['pose']), groundTopIntervalNed=copy.deepcopy(interval),
            path='native_takeoff_then_vertical_target_then_land', maximumRiseMeters=3.,
            minimumAirborneEnvelopeRiseMeters=rebuilt['supportPlaneClearance']['firstTestedAirborneRiseMeters'],
            initialGroundContactRequiresNativeDynamics=True, completeTakeoffPathVerified=False,
            requiresFreshGroundedStationaryState=True, requiresDynamicsStopMonitor=True,
            requiresSingleControlOwner=True),
        sourceAnalysis=copy.deepcopy(dossier['analysis']),
        requiresOnlinePositionCrosscheck=True, executionEligible=False,
        acceptedAsCompletionEvidence=False, taskCompletion=False,
        controlApplied=False, flightControlApplied=False,
        limitations=['Raw initial and complete takeoff corridor results remain unchanged.',
            'Above-support-plane free sampling omits the initial ground contact transition.',
            'Online bounds are required thresholds, not measured statistical localization accuracy.',
            'One scene generation and one short local simulation trial only; no hardware or inspection permit.'])
    profile['id'] = 'admission-' + _hash(_canonical(profile))[:32]
    return profile


def publish_profile(workspace, profile):
    """Publish one immutable deterministic JSON file; never write a latest pointer."""
    if not isinstance(profile, dict):
        raise ValueError('Profile must be a verified object')
    reference = profile.get('sourceCollision')
    collision_id, sha = _reference(reference, _COLLISION)
    rebuilt = build_profile(workspace, collision_id, sha)
    if not _same(profile, rebuilt):
        raise ValueError('Profile differs from independently rebuilt admission')
    raw = _canonical(rebuilt)
    root = profile_root(workspace)
    folder = root / rebuilt['id']
    folder.resolve().relative_to(root)
    folder.mkdir(parents=True, exist_ok=True)
    path = folder / 'profile.json'
    path.resolve().relative_to(root)
    try:
        with path.open('xb') as stream:
            stream.write(raw); stream.flush(); os.fsync(stream.fileno())
    except FileExistsError:
        if _read(path, profile_root(workspace)) != raw:
            raise ValueError('Immutable profile already exists with different bytes')
    return dict(id=rebuilt['id'], artifactSha256=_hash(raw),
                observedAt=rebuilt['observedAt'], validitySeconds=rebuilt['validitySeconds'], scope=SCOPE)


def load_profile(workspace, profile_id, sha):
    """Load by exact id/hash and revalidate every immutable source and derivation."""
    _reference(dict(id=profile_id, artifactSha256=sha), _PROFILE)
    raw = _read(profile_root(workspace) / profile_id / 'profile.json', profile_root(workspace))
    if _hash(raw) != sha:
        raise ValueError('Profile SHA256 mismatch')
    profile = _json(raw)
    if not isinstance(profile, dict) or profile.get('id') != profile_id or profile.get('scope') != SCOPE:
        raise ValueError('Profile identity or scope mismatch')
    collision_id, source_sha = _reference(profile.get('sourceCollision'), _COLLISION)
    rebuilt = build_profile(workspace, collision_id, source_sha)
    if not _same(rebuilt, profile):
        raise ValueError('Published profile differs from independently rebuilt admission')
    return profile
