"""Read-only preservation and recorded-artifact audit, with no SDK or service writes.

The only output is preservation_report.json beside this script. Historical
process-exit evidence is reported as historical; it is not a new live test.
"""
from datetime import datetime, timezone, timedelta
import hashlib
import json
from pathlib import Path
import sqlite3


FOLDER = Path(__file__).resolve().parent
WORKSPACE = FOLDER.parents[2]
DATA = WORKSPACE / 'research/mainline_20261020/runtime_data'
BASELINE = FOLDER.parent / 'validation_p1_12_20261031/baseline.json'
RUN = 'vertical-ed66cab6882046958ca15cad6ab45c7a'


def read(path):
    return json.loads(Path(path).read_text(encoding='utf-8'))


def digest(raw):
    return hashlib.sha256(raw).hexdigest()


def safe(path, root=WORKSPACE):
    path = Path(path)
    path.resolve().relative_to(root.resolve())
    return path


def file_hash(path):
    path = safe(path)
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def compare(expected, current):
    missing = sorted(set(expected) - set(current))
    changed = sorted(key for key in set(expected) & set(current) if expected[key] != current[key])
    added = sorted(set(current) - set(expected))
    return dict(expected=len(expected), current=len(current), unchanged=len(expected)-len(missing)-len(changed),
                missing=missing, changed=changed, added=added, originalPreserved=not missing and not changed,
                exact=not missing and not changed and not added)


def audit():
    baseline = read(BASELINE)
    comparisons = {}
    checks = {}
    with sqlite3.connect((DATA / 'runtime.sqlite3').as_uri() + '?mode=ro', uri=True) as db:
        db.execute('PRAGMA query_only=ON')
        for table in ('missions', 'events', 'execution_diagnostics', 'geometry_surveys'):
            current = {str(row[0]): digest(json.dumps(row, ensure_ascii=False).encode('utf-8'))
                       for row in db.execute('SELECT * FROM ' + table)}
            comparisons[table] = compare(baseline[table], current)
            checks[table + '_original_rows_preserved'] = comparisons[table]['originalPreserved']
            checks[table + '_namespace_unchanged'] = comparisons[table]['exact']
        camera = [json.loads(row[0]) for row in db.execute('SELECT data FROM camera_jobs')]
        old_camera = {item['id']: item for item in baseline['cameraJobs']}
        new_camera = {item['id']: item for item in camera}
        comparisons['cameraJobs'] = compare(old_camera, new_camera)
        checks['camera_job_records_preserved'] = comparisons['cameraJobs']['originalPreserved']
        checks['camera_job_namespace_unchanged'] = comparisons['cameraJobs']['exact']
        lease_count = db.execute('SELECT count(*) FROM control_lease').fetchone()[0]

    mission_artifacts = {str(path.relative_to(DATA)): file_hash(path)
                         for path in sorted((DATA / 'missions').rglob('*'))
                         if path.is_file() and 'observations' in path.parts}
    comparisons['missionArtifacts'] = compare(baseline['artifactHashes'], mission_artifacts)
    checks['mission_artifacts_preserved'] = comparisons['missionArtifacts']['originalPreserved']
    checks['mission_artifact_namespace_unchanged'] = comparisons['missionArtifacts']['exact']

    archives = baseline['previousArchiveHashes']
    missing = []
    changed = []
    pointer_changes = []
    checked = 0
    unchanged = 0
    for relative, expected in archives.items():
        path = safe(WORKSPACE / relative)
        if not path.is_file():
            missing.append(relative)
            continue
        actual = file_hash(path)
        checked += 1
        if actual == expected:
            unchanged += 1
        elif path.name == 'latest.json':
            pointer_changes.append(dict(path=relative, beforeSha256=expected, afterSha256=actual))
        else:
            changed.append(dict(path=relative, beforeSha256=expected, afterSha256=actual))
    comparisons['previousArchives'] = dict(expected=len(archives), checked=checked, unchanged=unchanged,
        missing=missing, changed=changed, latestPointerChanges=pointer_changes)
    checks['previous_archive_originals_preserved'] = not missing and not changed

    settings = Path.home() / 'Documents/AirSim/settings.json'
    # This named user file is intentionally outside the workspace; only its digest is retained.
    actual_settings = digest(settings.read_bytes())
    checks['global_airsim_settings_preserved'] = actual_settings == baseline['globalSettingsSha256']

    capture_root = DATA / 'motion_captures' / RUN
    capture = read(capture_root / 'state.json')
    native = read(DATA / 'vertical_trials' / RUN / 'state.json')
    packet = capture['packet']
    image = safe(packet['imageRef'], capture_root)
    depth = safe(packet['depthRef'], capture_root)
    metadata = image.parent / 'metadata.json'
    files = sorted(path for path in image.parent.iterdir() if path.is_file())
    capture_events = [json.loads(line) for line in (capture_root / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    native_events = [json.loads(line) for line in (DATA / 'vertical_trials' / RUN / 'events.jsonl').read_text(encoding='utf-8').splitlines()]
    worker = capture['workerStats']
    usage = capture['usage']
    window = capture['request']['window']
    binding = native['grant']['binding']
    opened = [e for e in native_events if e['kind'] == 'capture_window_opened']
    closed = [e for e in native_events if e['kind'] == 'capture_window_closed']
    checks.update({
        'capture_run_and_binding_exact': capture['runId'] == packet['runId'] == native['runId'] == RUN and capture['binding'] == packet['binding'] == window['binding'] == binding,
        'capture_metadata_exact': read(metadata) == packet,
        'capture_rgb_hash_exact': file_hash(image) == packet['sha256'],
        'capture_depth_hash_exact': file_hash(depth) == packet['depthSha256'],
        'capture_three_named_artifacts_only': {p.name for p in files} == {'rgb.png','depth_planar.npy','metadata.json'},
        'capture_exact_bytes_once': sum(p.stat().st_size for p in files) == packet['artifactBytes'] == usage['artifactBytes'] == worker['bytesObserved'],
        'capture_within_frozen_budget': usage['artifactBytes'] <= capture['budget']['maxArtifactBytes'],
        'capture_one_worker_request_reply': worker['processStarts'] == worker['requests'] == worker['replies'] == 1 and worker['queueCapacity'] == 1 and worker['queueOverflows'] == 0 and worker['protocolFault'] is None,
        'capture_accounting_once': usage['sensorFrameRequests'] == usage['sensorFramesPersisted'] == usage['acceptedObservations'] == 1 and usage['discardedObservations'] == usage['partialArtifacts'] == 0,
        'capture_one_request_journaled': sum(e['kind'] == 'capture_requested' for e in capture_events) == 1,
        'capture_worker_registered_before_request': next(i for i,e in enumerate(capture_events) if e['kind'] == 'capture_worker_registered') < next(i for i,e in enumerate(capture_events) if e['kind'] == 'capture_requested'),
        'capture_request_and_worker_exact': packet['captureRequestId'] == capture['request']['requestId'] and packet['workerId'] == capture['worker']['workerId'] and packet['ownerInstance'] == capture['ownerInstance'],
        'capture_recorded_exit_and_usage_confirmed': worker['exitConfirmed'] is True and capture['usageRecovery']['workerExitConfirmed'] is True and capture['usageRecovery']['state'] == 'reconciled' and capture['finalized'] is True,
        'capture_single_original_window': len(opened) == len(closed) == 1 and opened[0]['dwellExtended'] is False and window['windowId'] == opened[0]['window']['windowId'] == packet['windowId'],
        'capture_inside_recorded_sensor_window': all(int(opened[0]['window']['openedSensorTimestampNs']) <= int(packet[key]) <= int(closed[0]['closedSensorTimestampNs']) for key in ('sensorTimestampNs','depthTimestampNs')),
        'capture_rgbd_dimensions_640_360': (packet['intrinsics']['width'], packet['intrinsics']['height'], packet['depth']['width'], packet['depth']['height']) == (640,360,640,360),
        'capture_no_fake_mission': packet['ownerKind'] == 'motion_trial' and 'missionId' not in packet,
        'capture_semantic_result_unknown': capture['state'] == 'captured_unverified' and capture['missionSuccess'] == packet['missionSuccess'] == 'unknown' and packet['acceptedAsCompletionEvidence'] is False,
        'motion_recorded_native_ground_release': native['state'] == 'passed' and native['apiReleaseConfirmed'] is True and native['groundStopConfirmed'] is True and native['lastTelemetry']['landed'] is True and native['lastTelemetry']['apiControl'] is False,
    })
    paths = [image, depth, metadata, capture_root/'state.json', capture_root/'events.jsonl',
             DATA/'vertical_trials'/RUN/'state.json', DATA/'vertical_trials'/RUN/'events.jsonl']
    artifact_details = {p.relative_to(WORKSPACE).as_posix(): dict(bytes=p.stat().st_size, sha256=file_hash(p)) for p in paths}
    report = dict(recordedAt=datetime.now(timezone(timedelta(hours=8))).isoformat(),
        evidenceLabel='已核实（本次文件与只读SQLite审计）；飞行/退出为2026-10-31历史工件',
        scope='No services, SDK, capture, flight, model calls or accounting mutations; only this report is written.',
        baseline=BASELINE.relative_to(WORKSPACE).as_posix(), baselineRecordedAt=baseline['recordedAt'],
        checkCount=len(checks), passed=all(checks.values()), checks=checks,
        comparisons=comparisons, globalSettings=dict(path=str(settings), sha256=actual_settings),
        currentControlLeaseCount=lease_count, successfulRun=RUN,
        captureSummary=dict(usage=usage, processStarts=worker['processStarts'], requests=worker['requests'], replies=worker['replies'],
            recordedWorkerExitConfirmed=worker['exitConfirmed'], workerPidAtCapture=worker['workerPid'],
            liveWorkerProbePerformed=False, observationId=packet['observationId'], artifactBytes=packet['artifactBytes'],
            calibration=packet.get('calibration'), missionSuccess=packet['missionSuccess']),
        artifactDetails=artifact_details,
        exclusions=['New observation task records may be reconciled concurrently by the coordinator and are outside immutable legacy comparisons.',
                    'Historical PID/exit facts do not attest current service or scene health.',
                    'No comparison of source code to pre-hotfix test manifests is used to claim current-source full regression.'])
    (FOLDER / 'preservation_report.json').write_text(json.dumps(report, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    print(json.dumps(dict(passed=report['passed'], checks=report['checkCount'], failed=[k for k,v in checks.items() if not v],
        missions=comparisons['missions']['current'], events=comparisons['events']['current'],
        artifacts=comparisons['missionArtifacts']['current'], archives=checked, latestPointerChanges=len(pointer_changes)), ensure_ascii=False))
    return report['passed']


if __name__ == '__main__':
    raise SystemExit(not audit())
