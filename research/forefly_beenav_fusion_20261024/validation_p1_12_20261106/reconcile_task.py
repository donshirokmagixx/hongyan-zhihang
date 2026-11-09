"""Reconcile the completed historical run once; no capture or flight endpoints."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.data_lock import lock_available
from autms_runtime.process_identity import generation_alive

DATA=ROOT/'research/mainline_20261020/runtime_data'
TASK='observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf'
RUN='vertical-ed66cab6882046958ca15cad6ab45c7a'
BASE='http://127.0.0.1:5174/api/runtime/'
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
checks={}

def request(route,payload=None,binary=False):
    req=urllib.request.Request(BASE+route,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=10) as response:
        return (response.status,response.read()) if binary else json.load(response)

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

def check(name,value):
    checks[name]=bool(value)
    if not value:raise AssertionError(name)

def archive_hashes():
    return {p.relative_to(DATA).as_posix():hashlib.sha256(p.read_bytes()).hexdigest()
            for folder in (DATA/'vertical_trials'/RUN,DATA/'motion_captures'/RUN)
            for p in sorted(folder.rglob('*')) if p.is_file()}

try:
    health=request('health');deployment=json.loads((FOLDER/'review_services.json').read_text(encoding='utf-8'))
    check('workspace_version_and_instance',Path(health['workspace']).resolve()==ROOT and health['version']=='0.4.16' and health['instanceId']==deployment['runtimeInstance'])
    before=request('observation-tasks/'+TASK+'/report');save('before_report.json',before)
    check('exact_task_and_run',before['task']['id']==TASK and before['task']['runId']==RUN)
    trial=before['execution']['trial'];capture=before['observationCapture'];packet=capture['packet']
    check('historical_native_motion_passed',trial['runId']==RUN and trial['state']=='passed' and trial['quarantined'] is False)
    check('actual_ground_and_release_recorded',trial['groundStopConfirmed'] is True and trial['apiReleaseConfirmed'] is True and trial['lastTelemetry']['landed'] is True and trial['lastTelemetry']['apiControl'] is False)
    check('native_archive_not_rewritten_on_runtime_restart',hashlib.sha256((DATA/'vertical_trials'/RUN/'state.json').read_bytes()).hexdigest()==deployment['sourceSha256']['native'])
    check('capture_archive_not_rewritten_on_runtime_restart',hashlib.sha256((DATA/'motion_captures'/RUN/'state.json').read_bytes()).hexdigest()==deployment['sourceSha256']['capture'])
    check('capture_finalized_and_reconciled',capture['finalized'] is True and capture['usageRecovery']['state']=='reconciled' and capture['usageRecovery']['workerExitConfirmed'] is True)
    check('old_worker_generation_is_not_alive_now',generation_alive(capture['worker']['processIdentity']) is False)
    check('capture_lock_is_free_now',lock_available(DATA/'motion_captures'/RUN/'capture.lock'))
    check('one_original_request_and_reply',capture['usage']['sensorFrameRequests']==1 and capture['workerStats']['processStarts']==1 and capture['workerStats']['requests']==1 and capture['workerStats']['replies']==1)
    check('observation_is_exact_and_semantically_unknown',packet['runId']==RUN and packet['ownerKind']=='motion_trial' and 'missionId' not in packet and before['result']['semanticMission']=='unknown')
    originals=archive_hashes()
    first=request('observation-tasks/'+TASK+'/reconcile',{});save('reconcile_first.json',first)
    check('task_explicitly_reconciled',first['state']=='reconciled' and first['reconciliation']['replayed'] is False)
    check('contract_and_prior_events_preserved',first['contractSha256']==before['task']['contractSha256'] and first['events'][:-1]==before['task']['events'])
    check('task_marker_removed',not (DATA/'observation_task_dispatch_unresolved.json').exists())
    task_path=DATA/'observation_tasks'/(TASK+'.json');first_raw=task_path.read_bytes()
    second=request('observation-tasks/'+TASK+'/reconcile',{});save('reconcile_second.json',second)
    check('repeated_reconciliation_changes_no_bytes_or_events',first==second and task_path.read_bytes()==first_raw)
    report=request('observation-tasks/'+TASK+'/report');save('after_report.json',report)
    check('separate_results_remain_honest',report['result']['motion']=='passed' and report['result']['capture']=='captured_unverified' and report['result']['controlSession']=='released' and report['result']['semanticMission']=='unknown' and report['acceptedAsCompletionEvidence'] is False)
    check('derived_completed_unverified',report['task']['derivedState']=='completed_unverified')
    artifact_results=[]
    for name,expected in [('rgb.png',packet['sha256']),('depth_planar.npy',packet['depthSha256']),('metadata.json',None)]:
        status,raw=request('horizontal-observation-trials/'+RUN+'/artifacts/'+packet['observationId']+'/'+name,binary=True)
        digest=hashlib.sha256(raw).hexdigest()
        check('http_'+name+'_exact',status==200 and (digest==expected if expected else json.loads(raw)==packet))
        artifact_results.append(dict(name=name,status=status,bytes=len(raw),sha256=digest))
    save('http_artifacts.json',artifact_results)
    check('all_native_and_capture_artifacts_unchanged',archive_hashes()==originals)
    check('capture_costs_unchanged',report['observationCapture']['usage']==capture['usage'])
    after_health=request('health');save('health_after.json',after_health)
    check('no_task_or_capture_recovery_pending',not after_health['observationTaskRecoveryPending'] and not after_health['motionCapturePending'] and not after_health['captureRecoveryPending'])
    check('no_new_motion_or_capture_ownership',not any((DATA/name).exists() for name in ('vertical_trial_unresolved.json','motion_capture_unresolved.json','execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json')))
    check('general_flight_and_semantic_completion_still_disabled',after_health['capabilities']['flight'] is False and after_health['capabilities']['visualCompletion'] is False)
finally:
    save('reconciliation_checks.json',dict(recordedAt=datetime.now(timezone.utc).isoformat(),scope='historical completed run reconciliation and HTTP artifacts; no new simulator/model requests',passed=bool(checks) and all(checks.values()),checkCount=len(checks),checks=checks))
print(json.dumps(dict(passed=True,checkCount=len(checks),taskId=TASK,runId=RUN)))
