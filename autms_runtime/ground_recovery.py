"""Read-only verification of archived contact for explicit ground-only recovery.

This freezes a consistent local journal prefix. It is not a live ground check,
an authenticated defence against rewriting the whole local archive, or a flight
permission. The sole worker must independently check the current scene and fresh
stationary telemetry before it can use the resulting internal proof.
"""
import copy
from datetime import datetime, timedelta, timezone
import hashlib
import json
import math
from pathlib import Path
import re

from .vertical_guard import _binding, _limits, _point, _telemetry
from .vertical_trial import VerticalTrial, _crosscheck


_RUN = re.compile(r'vertical-[a-f0-9]{32}')
_RECEIPT = re.compile(r'vertical-receipt-[a-f0-9]{32}')
_KINDS = {'trial_reserved', 'control_intent', 'control_returned', 'telemetry',
          'quarantined', 'landing_contact_candidate'}
_ACTIONS = {'enable', 'takeoff', 'climb', 'end_position_control', 'nudge_vertical',
            'stop', 'hover', 'land', 'disarm', 'release'}


def _now_utc():
    return datetime.now(timezone.utc)


def _time(value):
    if not isinstance(value, str):
        raise ValueError('Archive timestamp must include a timezone')
    try:
        stamp = datetime.fromisoformat(value.replace('Z', '+00:00'))
        if stamp.tzinfo is None or stamp.utcoffset().total_seconds() != 0:
            raise ValueError('Archive timestamp must be UTC')
        return stamp
    except (ValueError, OverflowError):
        raise ValueError('Invalid UTC archive timestamp') from None


def _json(raw):
    def pairs(items):
        value = {}
        for key, item in items:
            if key in value:
                raise ValueError('Duplicate archive field')
            value[key] = item
        return value
    def invalid(_):
        raise ValueError('Non-finite archive field')
    try:
        return json.loads(raw.decode('utf-8'), object_pairs_hook=pairs,
                          parse_constant=invalid)
    except UnicodeError:
        raise ValueError('Archive is not UTF-8') from None


def _read(path, root, maximum):
    resolved = path.resolve()
    resolved.relative_to(root)
    if resolved.stat().st_size > maximum:
        raise ValueError('Recovery archive exceeds the read limit')
    raw = resolved.read_bytes()
    if len(raw) > maximum:
        raise ValueError('Recovery archive grew beyond the read limit')
    return raw


def _number(value):
    try:
        valid = type(value) in (int, float) and math.isfinite(value) and value >= 0
    except OverflowError:
        valid = False
    if not valid:
        raise ValueError('Invalid archived monotonic time')
    return float(value)


def _near_origin(point, origin):
    return (abs(point['z'] - origin['z']) <= .12 and
            math.hypot(point['x'] - origin['x'], point['y'] - origin['y']) <= .2)


def _distance(a, b):
    return math.sqrt(sum((a[axis] - b[axis]) ** 2 for axis in ('x', 'y', 'z')))


def _validate_native_ground(state, events, telemetry, intents, original, rebound, limits, origin):
    """A distinct support basis: grounded observations and no flight commands.

    The final observation time is not a collision timestamp. The live executor
    must still prove fresh stationary support before any ground-only recovery.
    """
    if (state.get('landingCommandSent') is not False or state.get('landingAttempts', 0) != 0 or
        state.get('targetReached') is not False or state.get('groundRecovery')):
        raise ValueError('Native ground recovery cannot include a landing or previous recovery episode')
    for field in ('maxHeightMeters', 'maxHorizontalDriftMeters'):
        if _number(state.get(field)) > .02:
            raise ValueError('Native ground history reports motion outside its registered origin')
    if events[0].get('state') != 'queued':
        raise ValueError('Native ground history has no initial queued reservation')
    initial = _telemetry(events[0].get('groundReference'))
    initial_cross = events[0].get('positionCrosscheck')
    if not isinstance(initial_cross, dict):
        raise ValueError('The initial native ground reference is incomplete')
    initial_raw = dict(initial, referencePosition=initial_cross.get('referencePosition'),
                       positionSampleSkewSeconds=initial_cross.get('positionSampleSkewSeconds'))
    _, checked = _crosscheck(initial_raw)
    stationary = min(.05, limits['stationarySpeedMetersPerSecond'])
    point = _point(initial['position'])
    if (initial_cross != checked or state.get('initialSensorTimestampNs') != initial['sensorTimestampNs'] or
        not initial['landed'] or initial['apiControl'] or
        initial['speed'] > stationary or initial['tiltDeg'] > 5 or
        _distance(point, origin) > .01 or _distance(checked['referencePosition'], origin) > .02):
        raise ValueError('No initial native grounded and released origin is established')
    phases = {'queued', 'armed', 'stopping', 'holding', 'ground_stopping'}
    actions = [row['action'] for row in intents]
    if (not 1 <= len(actions) <= 5 or actions[0] != 'enable' or actions.count('enable') != 1 or
        actions[1:] != [action for _ in range((len(actions) - 1) // 2) for action in ('stop', 'hover')] or
        intents[0].get('state') != 'queued' or any(row.get('state') not in phases for row in intents)):
        raise ValueError('Native ground recovery forbids flight, release or an unregistered command episode')
    quarantine = [i for i, row in enumerate(events) if row['kind'] == 'quarantined']
    if quarantine != [len(events) - 1]:
        raise ValueError('Native ground recovery requires a single final quarantine episode')
    enable_return_index = next(i for i, row in enumerate(events)
                               if row['kind'] == 'control_returned' and row['action'] == 'enable')
    last_stamp = int(initial['sensorTimestampNs'])
    for row, sample, index in telemetry:
        raw = row['sample']
        guard = row.get('guard')
        if not isinstance(guard, dict) or _binding(guard.get('binding')) != original:
            raise ValueError('Native ground observations are not bound to the archived plan')
        if (row.get('state') not in phases or not sample['landed'] or sample['speed'] > stationary or
            sample['tiltDeg'] > 5 or _distance(sample['position'], point) > .02 or
            _distance(_point(raw['referencePosition']), point) > .02 or
            int(sample['sensorTimestampNs']) <= last_stamp or
            sample['apiControl'] != (index > enable_return_index)):
            raise ValueError('Archived native ground or API ownership continuity is not established')
        last_stamp = int(sample['sensorTimestampNs'])
    if not telemetry or not telemetry[-1][1]['apiControl']:
        raise ValueError('Native ground recovery has no held API ownership observation')
    # The admission-to-first-worker delay can itself trigger this failure. Do
    # not call that unobserved gap fresh; require a complete fresh final tail.
    maximum_gap = min(.5, limits['maxTelemetryAgeSeconds'])
    tail_start = len(telemetry) - 1
    for index in range(len(telemetry) - 1, 0, -1):
        row, sample, _ = telemetry[index]
        prior_row, prior_sample, _ = telemetry[index - 1]
        gaps = (row['monotonicSeconds'] - prior_row['monotonicSeconds'],
                (int(sample['sensorTimestampNs']) - int(prior_sample['sensorTimestampNs'])) / 1e9,
                (_time(row['recordedAt']) - _time(prior_row['recordedAt'])).total_seconds())
        if any(gap < 0 or gap > maximum_gap for gap in gaps) or gaps[1] <= 0:
            break
        tail_start = index - 1
    first_row, first_sample, _ = telemetry[tail_start]
    last_row, last_sample, last_index = telemetry[-1]
    durations = (last_row['monotonicSeconds'] - first_row['monotonicSeconds'],
                 (int(last_sample['sensorTimestampNs']) - int(first_sample['sensorTimestampNs'])) / 1e9,
                 (_time(last_row['recordedAt']) - _time(first_row['recordedAt'])).total_seconds())
    if any(duration < 1. for duration in durations):
        raise ValueError('Native ground recovery needs one second of fresh final observations')
    if _time(events[-1]['recordedAt']) - _time(last_row['recordedAt']) > timedelta(seconds=maximum_gap):
        raise ValueError('Native ground quarantine is not associated with the final observed episode')
    metadata = dict(supportBasis='continuous_native_ground_without_takeoff',
        nativeGroundObservation=dict(sensorTimestampNs=last_sample['sensorTimestampNs'],
            position=copy.deepcopy(last_sample['position']), referencePosition=copy.deepcopy(last_row['sample']['referencePosition']),
            eventIndex=last_index, origin=copy.deepcopy(origin), allArchivedObservationsGrounded=True,
            flightCommandsPresent=False, finalContinuousSeconds=min(durations),
            collisionEvidenceUsed=False, timestampMeaning='native_ground_observation_not_collision'))
    return rebound, point, last_sample['sensorTimestampNs'], metadata


def _validate_archive(state, events, run_id, executor_instance, scene_identity, now):
    if (not isinstance(state, dict) or state.get('runId') != run_id or
        state.get('state') != 'quarantined' or state.get('quarantined') is not True or
        state.get('reason') not in ('landing_not_confirmed', 'telemetry_receive_timeout')):
        raise ValueError('Only a supported quarantined ground episode is recoverable')
    grant = state.get('grant')
    VerticalTrial._validate_stored_grant(grant)
    original = _binding(grant['binding'])
    rebound = _binding(dict(original, executorInstance=executor_instance,
                             sceneGeneration=scene_identity))
    if original['runId'] != run_id or rebound['sceneGeneration'] != original['sceneGeneration']:
        raise ValueError('Recovery belongs to another run or scene generation')
    limits = _limits(grant['limits'])
    origin = _point(grant['origin'])
    native_ground = state['reason'] == 'telemetry_receive_timeout'
    if (limits['landingAllowed'] is not True or not native_ground and
        (state.get('landingCommandSent') is not True or state.get('landingAttempts') != 1)):
        raise ValueError('No independent landing permission or unique landing command')
    if not events or not isinstance(events[0], dict) or events[0].get('kind') != 'trial_reserved':
        raise ValueError('Recovery archive has no reservation origin')

    previous_mono = previous_utc = None
    outstanding = None
    intents = []
    landed_request = None
    landed_return = None
    telemetry = []
    reservations = 0
    receipt_ids = set()
    for index, row in enumerate(events):
        if (not isinstance(row, dict) or row.get('runId') != run_id or
            row.get('kind') not in _KINDS):
            raise ValueError('Unknown or misassociated archive event')
        mono = _number(row.get('monotonicSeconds'))
        utc = _time(row.get('recordedAt'))
        if (utc > now or previous_mono is not None and mono < previous_mono or
            previous_utc is not None and utc < previous_utc):
            raise ValueError('Archive event clock is reversed or in the future')
        previous_mono, previous_utc = mono, utc
        kind = row['kind']
        if kind == 'trial_reserved':
            reservations += 1
        elif kind == 'control_intent':
            receipt = row.get('receiptId')
            action = row.get('action')
            if (outstanding is not None or action not in _ACTIONS or
                not isinstance(receipt, str) or not _RECEIPT.fullmatch(receipt) or
                receipt in receipt_ids or row.get('poseClamp') is not False or
                not isinstance(row.get('parameters'), dict)):
                raise ValueError('Ambiguous or unregistered archived control intent')
            expected = {'z': origin['z'] - 3.} if action == 'climb' else {}
            if row['parameters'] != expected:
                raise ValueError('Unregistered archived control parameters')
            outstanding = row
            receipt_ids.add(receipt)
            intents.append(row)
            if action == 'land':
                if landed_request is not None or row.get('state') != 'landing':
                    raise ValueError('Landing request is not unique')
                landed_request = row
        elif kind == 'control_returned':
            if (outstanding is None or row.get('action') != outstanding['action'] or row.get('state') != outstanding.get('state') or
                row.get('receiptId') != outstanding['receiptId']):
                raise ValueError('Missing or mismatched archived control receipt')
            if row['action'] == 'land':
                landed_return = row
            outstanding = None
        elif kind == 'telemetry':
            sample, cross = _crosscheck(row.get('sample'))
            if (row['sample'].get('simulatorPaused') is not False or
                row.get('positionCrosscheck') != cross):
                raise ValueError('Archived simulator reference is missing or inconsistent')
            if telemetry and int(sample['sensorTimestampNs']) <= int(telemetry[-1][1]['sensorTimestampNs']):
                raise ValueError('Archived telemetry does not advance')
            telemetry.append((row, sample, index))

    if (reservations != 1 or outstanding is not None or not intents or
        not native_ground and (not landed_request or not landed_return) or
        type(state.get('commandsSent')) is not int or state['commandsSent'] != len(intents)):
        raise ValueError('Incomplete reservation or native command ledger')
    last_intent = intents[-1]
    if state.get('lastIntent') != {key: last_intent[key] for key in ('action', 'parameters', 'receiptId')}:
        raise ValueError('State and command ledger disagree')
    if not telemetry or state.get('lastTelemetry') != telemetry[-1][0]['sample']:
        raise ValueError('State does not match the last archived observation')
    if native_ground:
        return _validate_native_ground(state, events, telemetry, intents, original, rebound, limits, origin)
    if (now - _time(landed_return['recordedAt'])).total_seconds() < 18.:
        raise ValueError('The original native landing request may still be running')

    baseline = state.get('landingCollisionBaselineNs')
    if not isinstance(baseline, str) or not baseline.isdigit():
        raise ValueError('The landing contact baseline is missing')
    landing_samples = [(row, sample, index) for row, sample, index in telemetry
                       if row['monotonicSeconds'] >= landed_return['monotonicSeconds']]
    contact = None
    preceding = None
    contact_metadata = None
    for row, sample, index in landing_samples:
        raw = row['sample']
        collision = raw.get('collisionTimestampNs')
        if (row.get('state') != 'landing' or not isinstance(collision, str) or
            not collision.isdigit()):
            raise ValueError('Unexplained observation phase after landing')
        collision = int(collision)
        # AirSim's persistent native collision time survives consumption of its
        # one-frame boolean flag. A false flag can support a new contact only
        # when a preceding landing observation independently brackets its
        # timestamp advance; never change the recorded flag to true.
        timestamp_advanced = False
        prior_collision = None
        if preceding is not None:
            prior_row, prior_sample, prior_index = preceding
            prior_collision = int(prior_row['sample']['collisionTimestampNs'])
            maximum_gap = min(.5, limits['maxTelemetryAgeSeconds'])
            gaps = (row['monotonicSeconds'] - prior_row['monotonicSeconds'],
                    (int(sample['sensorTimestampNs']) - int(prior_sample['sensorTimestampNs'])) / 1e9,
                    (_time(row['recordedAt']) - _time(prior_row['recordedAt'])).total_seconds())
            timestamp_advanced = (prior_collision >= int(baseline) and collision > prior_collision and
                collision >= int(prior_sample['sensorTimestampNs']) and gaps[1] > 0 and
                all(0 <= gap <= maximum_gap for gap in gaps))
        observed_flag = raw.get('hasCollided') is True
        observed_persistent_time = raw.get('hasCollided') is False and timestamp_advanced
        if ((observed_flag or observed_persistent_time) and collision > int(baseline) and
            0 <= int(sample['sensorTimestampNs']) - collision <= 2000000000 and
            sample['apiControl'] and sample['speed'] <= limits['maxSpeedMetersPerSecond'] and
            sample['tiltDeg'] <= 5 and _near_origin(sample['position'], origin)):
            point = _point(raw['referencePosition'])
            if not _near_origin(point, origin) or _distance(point, sample['position']) > .02:
                raise ValueError('Impact reference is not at the registered ground point')
            contact = (row, sample, index, point, str(collision))
            if observed_persistent_time:
                basis = 'native_collision_timestamp_advanced_then_continuous_support'
                detail = dict(supportBasis=basis, originalHasCollided=False,
                    landingBaselineTimestampNs=baseline, previousTimestampNs=str(prior_collision),
                    currentTimestampNs=str(collision), previousSensorTimestampNs=prior_sample['sensorTimestampNs'],
                    sensorTimestampNs=sample['sensorTimestampNs'],
                    previousEventIndex=prior_index, eventIndex=index,
                    ageSeconds=(int(sample['sensorTimestampNs']) - collision) / 1e9,
                    timestampAdvancedSincePreviousLandingObservation=True,
                    nativeTimestampPreserved=True, collisionFlagRewritten=False)
                # Keep the existing generic category for already loaded
                # four-argument drivers. It means an archived fresh native
                # contact, not necessarily a sampled hasCollided=True flag.
                contact_metadata = dict(supportBasis='archived_fresh_landing_contact',
                    supportBasisDetail=basis, nativeCollisionObservation=detail)
            break
        preceding = row, sample, index
    if contact is None:
        raise ValueError('No new native landing contact is present in the archive')
    first, first_sample, contact_index, point, collision_stamp = contact
    if any(row['kind'] == 'control_intent' for row in events[contact_index + 1:]):
        raise ValueError('A later control intent invalidates the archived contact prefix')

    maximum_gap = min(.5, limits['maxTelemetryAgeSeconds'])
    stationary = min(.05, limits['stationarySpeedMetersPerSecond'])
    previous = None
    stable = None
    for row, sample, index in landing_samples:
        if index < contact_index:
            continue
        raw = row['sample']
        if (not sample['apiControl'] or sample['tiltDeg'] > 5 or
            not _near_origin(sample['position'], origin) or
            _distance(point, sample['position']) > .02 or
            _distance(point, _point(raw['referencePosition'])) > .02):
            raise ValueError('Continuous support at the contact point is not established')
        if previous is not None:
            prior_row, prior_sample = previous
            gaps = (row['monotonicSeconds'] - prior_row['monotonicSeconds'],
                    (int(sample['sensorTimestampNs']) - int(prior_sample['sensorTimestampNs'])) / 1e9,
                    (_time(row['recordedAt']) - _time(prior_row['recordedAt'])).total_seconds())
            if any(gap < 0 or gap > maximum_gap for gap in gaps) or gaps[1] <= 0:
                raise ValueError('Contact observations contain a gap or reversed time')
        previous = row, sample
        if stable is None and (row['monotonicSeconds'] - first['monotonicSeconds'] > 2. or
                int(sample['sensorTimestampNs']) - int(first_sample['sensorTimestampNs']) > 2000000000):
            raise ValueError('Impact did not settle in the bounded contact window')
        if sample['speed'] <= stationary:
            if stable is None:
                stable = row, sample
        elif stable is not None:
            raise ValueError('Motion resumed after contact settling began')
    if stable is None or previous is None:
        raise ValueError('Contact has no stationary observations')
    last_row, last_sample = previous
    stable_row, stable_sample = stable
    if (last_row['monotonicSeconds'] - stable_row['monotonicSeconds'] < 1. or
        int(last_sample['sensorTimestampNs']) - int(stable_sample['sensorTimestampNs']) < 1000000000):
        raise ValueError('Contact needs at least one second of continuous stationary support')
    return rebound, point, collision_stamp, contact_metadata


def build_ground_recovery_proof(store, run_id, executor_instance, scene_identity):
    """Freeze one verified archive; no SDK, process operation or disk mutation.

    ``scene_identity`` must come from the caller's current scene inspection, not
    an HTTP client's declaration. The returned proof still requires live checks.
    """
    if not isinstance(run_id, str) or not _RUN.fullmatch(run_id):
        raise ValueError('Invalid vertical run identity')
    root = Path(store.root).resolve()
    folder = root / 'vertical_trials' / run_id
    files = (root / 'vertical_trial_unresolved.json', folder / 'state.json', folder / 'events.jsonl')
    maximums = (256 * 1024, 256 * 1024, 16 * 1024 * 1024)
    blobs = tuple(_read(path, root, maximum) for path, maximum in zip(files, maximums))
    marker, state = (_json(raw) for raw in blobs[:2])
    if marker != state:
        raise ValueError('Ownership marker and archived state disagree')
    raw_events = blobs[2]
    if not raw_events or not raw_events.endswith(b'\n'):
        raise ValueError('The event journal has a partial trailing write')
    lines = raw_events.splitlines()
    if any(not line.strip() for line in lines):
        raise ValueError('The event journal contains empty records')
    events = [_json(line) for line in lines]
    bound, point, contact, metadata = _validate_archive(state, events, run_id, executor_instance,
                                               scene_identity, _now_utc())
    if any(_read(path, root, maximum) != raw for path, maximum, raw in zip(files, maximums, blobs)):
        raise ValueError('Recovery archive changed during validation')
    reference = dict(path=str(files[2].resolve()), sha256=hashlib.sha256(raw_events).hexdigest())
    from .vertical_trial import make_ground_recovery_proof
    proof = make_ground_recovery_proof(copy.deepcopy(bound), copy.deepcopy(point), reference, contact)
    if metadata is not None:
        data = getattr(proof, '_data', None)
        if not isinstance(data, dict):
            raise ValueError('Supplemental support metadata requires an internal recovery proof')
        data.update(copy.deepcopy(metadata))
    return proof
