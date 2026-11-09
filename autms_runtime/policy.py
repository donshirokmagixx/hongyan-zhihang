"""Pure validation / shadow decisions; predictions never satisfy evidence."""
import math
from .configuration import VERSION_KEYS


def finite(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool) and math.isfinite(value)


def validate_proposal(proposal, observation, contract, now_ns, path_is_free=None):
    reasons = []
    keys = ('missionId', 'taskVersion', 'sceneVersion', 'mapVersion')
    if contract.get('runConfigDigest'):
        keys = ('missionId',) + VERSION_KEYS
        for key in ('runId', 'commandVersion', 'taskIndex'):
            if proposal.get(key) is None or proposal.get(key) != observation.get(key):
                reasons.append(key + '_mismatch')
        for key in ('runId', 'commandVersion', 'taskIndex'):
            if contract.get(key) is None:
                reasons.append('current_' + key + '_required')
            elif proposal.get(key) != contract[key] or type(proposal.get(key)) is not type(contract[key]):
                reasons.append(key + '_mismatch')
    for key in keys:
        if not proposal.get(key) or proposal.get(key) != contract.get(key) or observation.get(key) != contract.get(key):
            reasons.append(key + '_mismatch')
    if not proposal.get('observationId') or proposal.get('observationId') != observation.get('observationId'):
        reasons.append('observation_mismatch')
    if not finite(proposal.get('validUntilMonotonicNs')) or proposal['validUntilMonotonicNs'] <= now_ns:
        reasons.append('proposal_expired')
    age = now_ns - observation.get('receivedMonotonicNs', 0) if finite(observation.get('receivedMonotonicNs')) else -1
    if age < 0 or age > 5_000_000_000:
        reasons.append('observation_stale')
    if not proposal.get('clockSessionId') or proposal.get('clockSessionId') != observation.get('clockSessionId'):
        reasons.append('clock_session_mismatch')
    if proposal.get('frame') != 'airsim_ned':
        reasons.append('unsupported_coordinate_frame')
    waypoint = proposal.get('waypoint')
    if 'waypoint' in proposal:
        if not isinstance(waypoint, dict) or not all(finite(waypoint.get(k)) for k in ('x', 'y', 'z')):
            reasons.append('invalid_waypoint')
        else:
            body = observation.get('bodyEstimateAfter', {})
            # Never substitute camera pose for the vehicle's navigation estimate.
            position = body.get('pose') if body.get('available') else None
            if (not isinstance(position, dict) or not all(finite(position.get(k)) for k in ('x', 'y', 'z')) or
                body.get('source') != 'getMultirotorState.kinematics_estimated' or body.get('frame') != 'airsim_ned' or
                not finite(body.get('receivedMonotonicNs')) or not 0 <= now_ns-body['receivedMonotonicNs'] <= 1_000_000_000):
                reasons.append('fresh_body_estimate_required')
            elif path_is_free is None or not path_is_free(position, waypoint):
                reasons.append('complete_path_not_validated')
    return dict(accepted=not reasons, reasons=reasons, executionMode='shadow')


def decide(observation, contract, count):
    if count >= contract['budget']['maxObservations']:
        return dict(action='stop_unconfirmed', reason='observation_budget_exhausted')
    return dict(action='observe', reason='visual_verifier_not_calibrated', executionMode='shadow',
                suggestedCameraPitchDegrees=-75 if count % 2 else -90)


def completion(evidence, constraints):
    required = ('target_identity', 'required_region_visible', 'fresh_evidence')
    if any(c.get('state') == 'violated' for c in constraints):
        return 'violated'
    if not evidence or not all(evidence.get(k) == 'satisfied' for k in required):
        return 'unknown'
    return 'satisfied' if all(c.get('state') == 'satisfied' for c in constraints) else 'unknown'


def world_relation(a, b, relation):
    """AirSim NED x=north, y=east. Inputs must already be localized world points."""
    if not a or not b:
        return 'unknown'
    tests = {'north_of': a['x'] > b['x'], 'south_of': a['x'] < b['x'],
             'east_of': a['y'] > b['y'], 'west_of': a['y'] < b['y']}
    return ('satisfied' if tests[relation] else 'violated') if relation in tests else 'unknown'
