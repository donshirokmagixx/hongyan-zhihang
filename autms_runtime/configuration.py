"""Frozen, declared run configuration. No map clearance or simulator control implied."""
import copy
import hashlib
import json
from pathlib import Path
if __package__:
    from .regions import load_region,region_digest,validate_region
else:
    from regions import load_region,region_digest,validate_region

VERSION_KEYS = ('taskVersion', 'planVersion', 'sceneVersion', 'mapVersion',
                'sensorVersion', 'homeVersion', 'runConfigId', 'runConfigDigest')
CONTEXT_KEYS = ('missionId', 'runId', 'commandVersion', 'taskIndex') + VERSION_KEYS


def digest(configuration):
    encoded = json.dumps(configuration, sort_keys=True, separators=(',', ':'),
                         ensure_ascii=False, allow_nan=False).encode('utf-8')
    return hashlib.sha256(encoded).hexdigest()


def configurations(workspace):
    file = Path(workspace) / 'research/mainline_20261020/assets/run_configurations.json'
    registry = json.loads(file.read_text(encoding='utf-8'))
    profiles = registry.get('profiles')
    if registry.get('schemaVersion') != '1.0' or not isinstance(profiles, list) or not profiles:
        raise ValueError('Invalid run configuration registry')
    ids = set()
    for profile in profiles:
        validate_configuration(profile)
        if profile['id'] in ids:
            raise ValueError('Duplicate run configuration ID')
        ids.add(profile['id'])
    if registry.get('defaultId') not in ids:
        raise ValueError('Missing default run configuration')
    return registry


def validate_configuration(profile):
    if not isinstance(profile, dict):
        raise ValueError('Invalid run configuration')
    for key in ('id', 'sceneVersion', 'mapVersion', 'sensorVersion', 'homeVersion'):
        if not isinstance(profile.get(key), str) or not 1 <= len(profile[key]) <= 160:
            raise ValueError('Invalid run configuration field: ' + key)
    if type(profile.get('planVersion')) is not int or profile['planVersion'] < 1:
        raise ValueError('Invalid plan version')
    # This registry cannot silently enable flight or certify a new scene/map.
    if (profile.get('executionScope') != 'read_only_shadow' or
        profile.get('coordinateFrame') != 'airsim_ned' or
        profile.get('sceneVersion') != 'city_environ_v1' or
        profile.get('mapReview') != 'not_reviewed_for_motion' or
        profile.get('homeRegistration') != 'not_registered'):
        raise ValueError('Run configuration exceeds the current read-only capability')
    sensor = profile.get('sensor')
    if not isinstance(sensor, dict):
        raise ValueError('Missing sensor configuration')
    if (not isinstance(sensor.get('cameraName'), str) or not sensor['cameraName'] or
        not isinstance(sensor.get('vehicleName'), str)):
        raise ValueError('Invalid camera/vehicle identity')
    if any(type(sensor.get(key)) is not int or not 2 <= sensor[key] <= 4096 for key in ('width', 'height')):
        raise ValueError('Invalid sensor dimensions')
    if type(sensor.get('horizontalFovDegrees')) not in (int, float) or not 0 < sensor['horizontalFovDegrees'] < 179:
        raise ValueError('Invalid sensor FOV')
    if 'regionSnapshot' in profile:
        region=profile['regionSnapshot']
        validate_region(region)
        if (region['id']!=profile.get('regionId') or region['sceneVersion']!=profile['sceneVersion'] or
            region['mapVersion']!=profile['mapVersion'] or region_digest(region)!=profile.get('regionDigest')):
            raise ValueError('Region/configuration identity mismatch')


def resolve_configuration(workspace, config_id=None):
    registry = configurations(workspace)
    chosen = registry['defaultId'] if config_id is None else config_id
    if not isinstance(chosen, str) or not chosen:
        raise ValueError('runConfigId must identify a registered configuration')
    profile = next((p for p in registry['profiles'] if p['id'] == chosen), None)
    if profile is None:
        raise ValueError('Unknown runConfigId: ' + chosen)
    result=copy.deepcopy(profile)
    if result.get('regionId'):
        region=load_region(workspace,result['regionId'])
        result.update(regionSnapshot=region,regionDigest=region_digest(region))
        validate_configuration(result)
    return result


def bind_configuration(contract, profile):
    validate_configuration(profile)
    contract.update({key: profile[key] for key in VERSION_KEYS
                     if key in profile})
    contract.update(runConfigId=profile['id'], runConfigDigest=digest(profile),
                    runConfiguration=copy.deepcopy(profile), observationSchemaVersion='3.0')
    return contract


def capture_context(record):
    contract = record['contract']
    profile = contract.get('runConfiguration')
    validate_configuration(profile)
    if contract.get('runConfigDigest') != digest(profile) or contract.get('runConfigId') != profile['id']:
        raise ValueError('Frozen run configuration integrity mismatch')
    for key in ('planVersion', 'sceneVersion', 'mapVersion', 'sensorVersion', 'homeVersion'):
        if contract.get(key) != profile[key]:
            raise ValueError('Contract/configuration mismatch: ' + key)
    context = {key: contract[key] for key in VERSION_KEYS}
    context.update(missionId=record['id'], runId=record['runId'],
                   commandVersion=record.get('commandVersion', 0), taskIndex=record.get('taskIndex', 0),
                   sensor=copy.deepcopy(profile['sensor']))
    return context


def observation_mismatches(packet, record):
    """Strict for new configurations; historical packets are never upgraded on read."""
    expected = capture_context(record)
    return [key + '_mismatch' for key in CONTEXT_KEYS
            if packet.get(key) != expected[key] or type(packet.get(key)) is not type(expected[key])]
