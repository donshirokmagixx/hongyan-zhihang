"""Resolve recorded artifacts by task/observation identity, never by client file paths."""
import hashlib
import json
from pathlib import Path
from .configuration import VERSION_KEYS


def sha256(file):
    digest = hashlib.sha256()
    with Path(file).open('rb') as stream:
        for block in iter(lambda: stream.read(1024*1024), b''):
            digest.update(block)
    return digest.hexdigest()


def observation(store, mission_id, observation_id):
    mission = store.get(mission_id)
    packet = next((e['payload'] for e in store.events(mission_id) if e['eventType'] == 'observation_captured'
                   and e['payload'].get('observationId') == observation_id), None)
    if packet is None:
        raise ValueError('Observation not recorded in this mission')
    if packet.get('missionId') != mission_id or packet.get('runId') != mission['runId']:
        raise ValueError('Observation provenance mismatch')
    if mission['contract'].get('runConfigDigest'):
        for key in VERSION_KEYS:
            if packet.get(key) != mission['contract'].get(key):
                raise ValueError('Observation configuration mismatch: ' + key)
    root = (store.root/'missions'/mission_id/'observations').resolve()
    image = Path(packet['imageRef']).resolve()
    image.relative_to(root)
    if sha256(image) != packet['sha256']:
        raise ValueError('Image hash mismatch')
    return packet, image


def depth_file(store, packet):
    if not packet.get('depthRef') or not packet.get('depthSha256'):
        raise ValueError('No integrity-checked depth artifact')
    file = Path(packet['depthRef']).resolve()
    file.relative_to((store.root/'missions'/packet['missionId']/'observations').resolve())
    if sha256(file) != packet['depthSha256']:
        raise ValueError('Depth hash mismatch')
    return file


def perception_result(store, result, packet):
    """Check both the inference source and its immutable sidecar before use/export."""
    for key in ('missionId','runId','observationId','taskVersion','planVersion',
                'sceneVersion','mapVersion','sensorVersion','homeVersion','runConfigId','runConfigDigest',
                'commandVersion','taskIndex','clockSessionId','sensorTimestampNs'):
        if result.get(key) != packet.get(key):
            raise ValueError('Perception provenance mismatch: '+key)
    if result.get('sourceImageSha256') != packet['sha256']:
        raise ValueError('Perception source image mismatch')
    file = Path(result['artifactRef']).resolve()
    file.relative_to((store.root/'missions'/packet['missionId']/'observations').resolve())
    if not result.get('artifactSha256') or sha256(file) != result['artifactSha256']:
        raise ValueError('Feature artifact hash mismatch')
    saved = json.loads(file.read_text(encoding='utf-8'))
    if any(result.get(key) != value for key,value in saved.items()):
        raise ValueError('Perception event and artifact mismatch')
    if result.get('controlEligible') is not False or result.get('visualGoalVerified') != 'unknown':
        raise ValueError('Uncalibrated diagnostics cannot verify completion or control')
    return file
