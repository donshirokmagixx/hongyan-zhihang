"""Audit observed prefixes and their decisions; never replays AirSim commands."""
import argparse
import hashlib
import json
from pathlib import Path

from .store import Store
from .artifacts import depth_file
from .configuration import VERSION_KEYS


def audit(store, mid):
    mission = store.get(mid)
    observations = {}
    last_sensor = None
    errors, decisions = [], []
    for event in store.events(mid):
        payload = event['payload']
        if event['eventType'] == 'observation_captured':
            oid = payload['observationId']
            if oid in observations:
                errors.append('duplicate_observation:' + oid)
            for key in ('missionId', 'runId'):
                if payload.get(key) != (mid if key == 'missionId' else mission['runId']):
                    errors.append('observation_' + key + '_mismatch:' + oid)
            if mission['contract'].get('runConfigDigest'):
                for key in VERSION_KEYS:
                    if payload.get(key) != mission['contract'].get(key):
                        errors.append('observation_' + key + '_mismatch:' + oid)
            sensor = int(payload['sensorTimestampNs'])
            if last_sensor is not None and sensor <= last_sensor:
                errors.append('non_increasing_sensor_time:' + oid)
            last_sensor = sensor
            image = Path(payload['imageRef']).resolve()
            expected_root = (store.root / 'missions' / mid / 'observations').resolve()
            try:
                image.relative_to(expected_root)
                if hashlib.sha256(image.read_bytes()).hexdigest() != payload['sha256']:
                    errors.append('image_hash_mismatch:' + oid)
            except (ValueError, OSError):
                errors.append('image_missing_or_outside_run:' + oid)
            if payload.get('depthSha256'):
                try:
                    depth_file(store,payload)
                except (ValueError,OSError):
                    errors.append('depth_integrity_error:'+oid)
            observations[oid] = payload
        elif event['eventType'] == 'shadow_decision':
            oid = payload.get('observationId')
            if oid not in observations:
                errors.append('decision_without_observed_prefix:' + str(event['seq']))
            elif mission['contract'].get('runConfigDigest'):
                for key in ('missionId', 'runId', 'commandVersion', 'taskIndex') + VERSION_KEYS:
                    if payload.get(key) != observations[oid].get(key):
                        errors.append('decision_' + key + '_mismatch:' + str(event['seq']))
            decisions.append(dict(seq=event['seq'], observationId=oid,
                                  action=payload.get('action'), controlApplied=payload.get('controlApplied')))
            if payload.get('controlApplied') is not False:
                errors.append('decision_control_provenance_missing:' + str(event['seq']))
    return dict(missionId=mid, runId=mission['runId'], passed=not errors, errors=errors,
                observations=len(observations), decisions=decisions,
                scope='causal record and image integrity only; no control or perception performance claim')


def main():
    parser = argparse.ArgumentParser()
    parser.add_argument('--data-root', required=True)
    parser.add_argument('--mission', required=True)
    args = parser.parse_args()
    result = audit(Store(args.data_root), args.mission)
    print(json.dumps(result, ensure_ascii=False, indent=2))
    raise SystemExit(0 if result['passed'] else 1)


if __name__ == '__main__':
    main()
