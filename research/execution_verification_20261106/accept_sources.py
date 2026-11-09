"""Audit existing real records through 0.4.17; never start or replay a task.

The sole allowed POST creates an independent task-verification sidecar.  Source
records, capture workers, models, executor commands and AirSim are not invoked.
Run only after the record-review service has been started separately.
"""
import argparse
import datetime
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
import urllib.error
import urllib.parse
import urllib.request


FOLDER = Path(__file__).resolve().parent
ROOT = FOLDER.parents[1]
DATA = ROOT / 'research/mainline_20261020/runtime_data'
TASK_ID = 'observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf'
RUN_ID = 'vertical-ed66cab6882046958ca15cad6ab45c7a'
STABLE_KEYS = ('workspace', 'missions', 'events', 'execution_diagnostics',
               'geometry_surveys', 'leaseCount', 'cameraJobs', 'artifactHashes',
               'globalSettingsSha256', 'scene', 'previousArchiveHashes')


def now():
    return datetime.datetime.now(datetime.timezone(datetime.timedelta(hours=8))).isoformat()


def sha(raw):
    return hashlib.sha256(raw).hexdigest()


def save(name, value):
    (FOLDER / name).write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding='utf-8')


def require(condition, message):
    if not condition:
        raise AssertionError(message)


def snapshot_module():
    # Import the same read-only module used to produce baseline.json, not its
    # baseline.py caller (which intentionally creates a new baseline file).
    sys.dont_write_bytecode = True
    path = ROOT / 'research/forefly_beenav_fusion_20261024/validation_p1_11b_20261030/snapshot.py'
    spec = importlib.util.spec_from_file_location('p20_acceptance_snapshot', path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def fresh_service_identity(health):
    review = json.loads((FOLDER / 'review_services.json').read_text(encoding='utf-8'))
    require(review['ready'] is True and review['scope'] == 'record_review_only',
            'Prepared record-review services are not ready')
    require(health['instanceId'] == review['runtimeInstance']
            and health['pid'] == review['started']['runtime']['processIdentity']['pid'],
            'Runtime health no longer matches the freshly recorded service instance')
    spec = importlib.util.spec_from_file_location('p20_process_identity', ROOT / 'autms_runtime/process_identity.py')
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    identities = {}
    for name, service in review['started'].items():
        expected = service['processIdentity']
        actual = module.identity(expected['pid'])
        require(actual == expected, 'Prepared ' + name + ' process generation differs')
        identities[name] = actual
    return dict(runtimeInstance=health['instanceId'], processes=identities,
                reviewServicesSha256=sha((FOLDER / 'review_services.json').read_bytes()))


def manifest():
    value = {}
    for path in sorted(DATA.rglob('*')):
        if not path.is_file():
            continue
        name = path.relative_to(DATA).as_posix()
        # SQLite shared-memory/read locks can change during read-only snapshots;
        # all logical rows are checked independently against the saved baseline.
        if name in ('runtime.sqlite3-shm', 'runtime.sqlite3-wal'):
            continue
        value[name] = ('ownership-lock-size:' + str(path.stat().st_size)
                       if path.suffix == '.lock' else sha(path.read_bytes()))
    return value


def differences(before, after):
    return dict(changed=[key for key in before if key in after and before[key] != after[key]],
                removed=sorted(set(before) - set(after)), added=sorted(set(after) - set(before)))


class Api:
    def __init__(self, url):
        parsed = urllib.parse.urlsplit(url)
        require(parsed.scheme == 'http' and parsed.hostname in ('127.0.0.1', 'localhost')
                and parsed.path.rstrip('/') == '/api/runtime' and not parsed.query,
                'Acceptance only supports the explicit local runtime API')
        self.url = url.rstrip('/')
        self.http = urllib.request.build_opener(urllib.request.ProxyHandler({}))
        self.calls = []

    def request(self, route, payload=None):
        method = 'POST' if payload is not None else 'GET'
        require(method == 'GET' or route == 'task-verifications',
                'Only task-verification snapshot POSTs are permitted')
        require(not any(part in route.split('/') for part in ('start', 'commands', 'dispatch',
                'capture', 'analyze', 'reconcile', 'reconcile-capture')), 'Action endpoint forbidden')
        body = None if payload is None else json.dumps(payload, ensure_ascii=False).encode('utf-8')
        request = urllib.request.Request(self.url + '/' + route, data=body,
                                         headers={'Content-Type': 'application/json'}, method=method)
        with self.http.open(request, timeout=20) as response:
            raw = response.read()
            status = response.status
        value = json.loads(raw)
        self.calls.append(dict(method=method, route=route, status=status, responseSha256=sha(raw)))
        require(status == (201 if payload is not None else 200), 'Unexpected HTTP status')
        return value, raw

    def get(self, route):
        return self.request(route)[0]


def assert_safe(report, source):
    require(report['source'] == source and report['graph']['source'] == source
            and report['evaluation']['source'] == source, 'Snapshot source/run binding differs')
    require(report['snapshotOnly'] is True and report['executionEligible'] is False
            and report['acceptedAsCompletionEvidence'] is False, 'Snapshot unexpectedly authorizes execution/completion')
    require(report['evaluation']['executionEligible'] is False
            and report['evaluation']['acceptedAsCompletionEvidence'] is False,
            'Evaluation unexpectedly authorizes execution/completion')
    require(report['semanticSummary']['state'] == 'unknown', 'Uncalibrated semantic completion became known')
    require(report['newSensorRequests'] == 0 and report['newInferenceRequests'] == 0,
            'Snapshot reports new sensor/model calls')


def verify_source(api, label, source, operational):
    prefix = 'p20-real-' + label + '-20261106-v1'
    payload = dict(requestId=prefix, source=source)
    first, first_raw = api.request('task-verifications', payload)
    assert_safe(first, source)
    save(label + '_verification.json', first)
    disk = DATA / 'task_verifications' / (first['verificationId'] + '.json')
    frozen_hash = sha(disk.read_bytes())
    repeat, repeat_raw = api.request('task-verifications', payload)
    require(first == repeat and sha(disk.read_bytes()) == frozen_hash,
            'Identical request did not preserve response content and exact snapshot bytes')
    require(api.get('task-verifications/' + first['verificationId']) == first,
            'GET does not return the original frozen snapshot')
    second, _ = api.request('task-verifications', dict(requestId=prefix + '-comparison', source=source,
                            previousVerificationId=first['verificationId']))
    assert_safe(second, source)
    save(label + '_comparison.json', second)
    comparison = second['comparison']
    require(comparison['previousVerificationId'] == first['verificationId']
            and comparison['changedNodeIds'] == [], 'Stable source comparison unexpectedly changed')
    for key in ('evidenceAffectedNodeIds', 'orderRecheckNodeIds', 'actionsSelected'):
        require(comparison['impact'][key] == [], 'Unchanged comparison selected repairs/actions')
    query = urllib.parse.urlencode(dict(kind=source['kind'], sourceId=source['id'], runId=source['runId']))
    listed = api.get('task-verifications?' + query)['verifications']
    require(all(item['source'] == source for item in listed), 'List contains another source/run')
    require({first['verificationId'], second['verificationId']} <= {item['id'] for item in listed},
            'Source list misses saved snapshots')
    nodes = {node['nodeId']: node for node in first['evaluation']['nodes']}
    if operational:
        require(first['subject'] == 'operational_flow', 'Native task semantics were misclassified')
        require(set(nodes) == {'checkpoint', 'rgbd', 'return', 'release'}, 'Native task conditions differ')
        require(all(node['state'] == 'satisfied' for node in nodes.values()),
                'Existing real P1.12 run did not support all four execution conditions')
        require(first['evaluation']['overallState'] == 'satisfied', 'Operational graph unexpectedly incomplete')
    else:
        require(first['subject'] == 'semantic_requirements', 'Mission graph subject differs')
        require(nodes['capture']['state'] == 'satisfied', 'Existing mission capture was not supported')
        require(nodes['current_observation']['state'] != 'satisfied', 'Historical observation was considered current')
        require(first['evaluation']['overallState'] == 'unknown', 'Mission semantic requirements unexpectedly completed')
    require(not first['sourceIssues'], 'Real source has adapter issues: ' + str(first['sourceIssues']))
    require(sha(disk.read_bytes()) == frozen_hash, 'GET/list/comparison changed the earlier saved snapshot')
    return dict(source=source, verificationId=first['verificationId'], comparisonId=second['verificationId'],
                subject=first['subject'], nodes={key: node['state'] for key, node in nodes.items()},
                overallState=first['evaluation']['overallState'], semanticState='unknown',
                canonicalResponseSha256=sha(json.dumps(first, ensure_ascii=False, sort_keys=True).encode('utf-8')),
                idempotencyScope='equivalent JSON response and byte-identical persisted snapshot',
                snapshotSha256=frozen_hash,
                changedNodeIds=comparison['changedNodeIds'], newSensorRequests=0, newInferenceRequests=0,
                executionEligible=False, acceptedAsCompletionEvidence=False)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--url', default='http://127.0.0.1:5180/api/runtime')
    args = parser.parse_args()
    api = Api(args.url)
    baseline = json.loads((FOLDER / 'baseline.json').read_text(encoding='utf-8'))
    module = snapshot_module()
    acceptance = dict(recordedAt=now(), stage='P2.0', status='running', scope='existing_record_snapshot_only',
                      baselineSha256=sha((FOLDER / 'baseline.json').read_bytes()), sources={},
                      sensorRequests=0, modelRequests=0, executionRequests=0)
    before = after = None
    before_files = None
    try:
        health = api.get('health')
        require(health['version'] == '0.4.17' and health['capabilities']['taskEvidenceVerification'] is True,
                'Start the separately prepared 0.4.17 runtime before running acceptance')
        acceptance['freshServiceIdentity'] = fresh_service_identity(health)
        require(Path(health['workspace']).resolve() == ROOT and Path(health['dataRoot']).resolve() == DATA,
                'Service is not bound to the intended workspace/data root')
        require(health['activeMissionId'] is None and health['activeCameraJobId'] is None,
                'A mission or camera job is active')
        require(health['capabilities']['flight'] is False and health['capabilities']['visualCompletion'] is False,
                'General flight or semantic completion capability unexpectedly enabled')
        acceptance['health'] = health
        before = module.snapshot()
        mismatches = [key for key in STABLE_KEYS if baseline[key] != before[key]]
        require(not mismatches, 'Preflight source records differ from baseline: ' + ', '.join(mismatches))
        anchor = FOLDER / 'before_manifest.json'
        before_files = json.loads(anchor.read_text(encoding='utf-8')) if anchor.exists() else manifest()
        # Keep the earliest manifest when continuing an interrupted acceptance;
        # deterministic request IDs reuse any already saved audit sidecars.
        if not anchor.exists():
            save('before_snapshot.json', before)
            save('before_manifest.json', before_files)
        native = api.get('observation-tasks/' + TASK_ID)
        require(native['runId'] == RUN_ID and native['state'] == 'reconciled', 'P1.12 task/run identity is not final')
        missions = api.get('missions')['missions']
        candidates = sorted((m for m in missions if m['runId'] and m['state'] not in ('draft', 'running', 'paused')
                             and m.get('observationCount', 0)), key=lambda m: m['createdAt'], reverse=True)
        require(bool(candidates), 'No ended ordinary mission with observations is available')
        mission = candidates[0]
        sources_before = dict(observationTask=native, mission=mission,
                              missionEvents=api.get('missions/' + mission['id'] + '/events')['events'])
        save('source_records_before.json', sources_before)
        acceptance['sources']['native'] = verify_source(api, 'native', dict(kind='observation_task', id=TASK_ID, runId=RUN_ID), True)
        acceptance['sources']['mission'] = verify_source(api, 'mission', dict(kind='mission', id=mission['id'], runId=mission['runId']), False)
        sources_after = dict(observationTask=api.get('observation-tasks/' + TASK_ID),
                             mission=api.get('missions/' + mission['id']),
                             missionEvents=api.get('missions/' + mission['id'] + '/events')['events'])
        require(sources_before == sources_after, 'Source API records/events changed during acceptance')
        save('source_records_after.json', sources_after)
        acceptance['status'] = 'passed'
    except Exception as error:
        acceptance.update(status='failed', errorType=type(error).__name__, error=str(error))
    finally:
        after = module.snapshot()
        save('after_snapshot.json', after)
        after_files = manifest()
        save('after_manifest.json', after_files)
        changed = [key for key in STABLE_KEYS if baseline[key] != after[key]]
        delta = differences(before_files or {}, after_files)
        unexpected = [path for path in delta['added'] if not path.startswith('task_verifications/verification-')]
        preservation = dict(recordedAt=now(), baselineUnchanged=not changed, changedBaselineKeys=changed,
                            checkedBaselineKeys=list(STABLE_KEYS), fileDelta=delta,
                            unexpectedNewFiles=unexpected, expectedNewSidecars=[path for path in delta['added'] if path not in unexpected],
                            excludedVolatilePhysicalFiles=['runtime.sqlite3-shm', 'runtime.sqlite3-wal'],
                            databaseScope='all baseline logical rows and primary database bytes',
                            ownershipLocks='existing size checked; live Windows byte-range locks are not read',
                            sourceRecordsUnchanged=not changed and not delta['changed'] and not delta['removed'] and not unexpected)
        if before_files is None:
            preservation['sourceRecordsUnchanged'] = False
            preservation['reason'] = 'Preflight incomplete; no source-writing API was called'
        if not preservation['sourceRecordsUnchanged']:
            acceptance['status'] = 'failed'
            acceptance['preservationFailure'] = True
        save('preservation.json', preservation)
        acceptance.update(finishedAt=now(), calls=api.calls, preservation=preservation)
        save('acceptance.json', acceptance)
    print(json.dumps(dict(status=acceptance['status'], sources=acceptance['sources'],
                          evidence=str(FOLDER / 'acceptance.json')), ensure_ascii=False))
    return 0 if acceptance['status'] == 'passed' else 1


if __name__ == '__main__':
    sys.exit(main())
