"""Recompute flight, window, image ownership, process exit and immutable history."""
import hashlib
import json
import math
from pathlib import Path
import sys
import urllib.error
import urllib.request
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from snapshot import snapshot
from autms_runtime.data_lock import lock_available
from autms_runtime.motion_capture_ledger import MotionCaptureLedger,_process_alive
from autms_runtime.horizontal_admission import load_profile
from autms_runtime.vertical_guard import _binding

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(name,value):(FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}));BASE='http://127.0.0.1:5174/api/runtime/'
def request(route,value=None):
    req=urllib.request.Request(BASE+route,data=None if value is None else json.dumps(value).encode(),headers={'Content-Type':'application/json'})
    try:
        with HTTP.open(req,timeout=5) as response:return response.status,response.headers.get('Content-Type'),response.read()
    except urllib.error.HTTPError as error:return error.code,error.headers.get('Content-Type'),error.read()

baseline=read(FOLDER/'baseline.json');before=read(FOLDER/'before_live.json');final=snapshot();save('final.json',final)
report=read(FOLDER/'trial_report.json');state=report['trial'];capture=report['observationCapture'];packet=capture['packet']
run=state['runId'];origin=state['grant']['origin'];events=report['events']
samples=[e for e in events if e['kind'] in ('telemetry','horizontal_telemetry')];unique={}
for e in samples:
    stamp=e['sample']['sensorTimestampNs']
    if stamp in unique and unique[stamp]['sample']!=e['sample']:raise ValueError('One sensor stamp has contradictory observations')
    unique.setdefault(stamp,e)
samples=list(unique.values());horizontal=[e for e in events if e['kind']=='horizontal_telemetry']
opened=[e for e in events if e['kind']=='capture_window_opened'];closed=[e for e in events if e['kind']=='capture_window_closed']
intents=[e for e in events if e['kind']=='control_intent'];returned=[e for e in events if e['kind']=='control_returned']
root=ROOT/'research/mainline_20261020/runtime_data';folder=root/'motion_captures'/run
raw_capture_events=(folder/'events.jsonl').read_bytes();raw_capture_state=(folder/'state.json').read_bytes()
capture_events=[json.loads(line) for line in raw_capture_events.splitlines()]
window=capture['request']['window'];worker=capture['workerStats'];image=Path(packet['imageRef']);depth=Path(packet['depthRef']);metadata=image.parent/'metadata.json'
reference=read(FOLDER/'horizontal_reference.json');profile=load_profile(ROOT,reference['id'],reference['artifactSha256'])
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['previous_archives_unchanged']=all((ROOT/p).is_file() and sha(ROOT/p)==v for p,v in baseline['previousArchiveHashes'].items())
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['new_scene_preserved_during_trial']=before['scene']==final['scene']
checks['models_preserved_unloaded']=before['services']['perception']['pid']==final['services']['perception']['pid'] and all(not v['loaded'] for v in final['services']['perception']['models'].values())
checks['both_services_0415']=all(final['services'][name]['version']=='0.4.15' for name in ('runtime','executor'))
checks['regression_passed']=read(FOLDER/'checks_0415/checks.json')['passed'] is True
checks['tested_source_unchanged']=all(sha(ROOT/p)==v for p,v in read(FOLDER/'implementation_manifest.json').items())
checks['motion_passed_and_native_ground']=state['state']=='passed' and state['reason'] is None and state['lastTelemetry']['landed'] and not state['lastTelemetry']['apiControl'] and state['apiReleaseConfirmed']
checks['whole_path_rebuilt']=profile['pathCheck']['geometryState']=='clear' and profile['completeSweptVolume']['result']['coverageComplete'] and profile['rawOccupancyMasked'] is False
checks['mode_bound_without_general_flight']=state['captureMode']=='checkpoint_rgbd_once' and final['services']['runtime']['capabilities']['flight'] is False and final['services']['executor']['generalFlightEnabled'] is False
bound_plan=dict(profile=state['grant']['profileReference'],scene=profile['sceneProcessIdentity'],origin=origin,
    horizontalProfile=state['horizontalAuthorization']['reference'],captureMode='checkpoint_rgbd_once')
checks['mode_and_profiles_in_plan_hash']=hashlib.sha256(json.dumps(bound_plan,sort_keys=True).encode()).hexdigest()==state['grant']['binding']['planSha256']
native_folder=root/'vertical_trials'/run
checks['native_report_matches_archive']=read(native_folder/'state.json')==state and [json.loads(line) for line in (native_folder/'events.jsonl').read_text(encoding='utf-8').splitlines()]==events
checks['only_one_open_and_close']=len(opened)==len(closed)==1 and opened[0]['dwellExtended'] is False
checks['window_binding_matches_run']=window['binding']==state['grant']['binding']==packet['binding'] and window['windowId']==opened[0]['window']['windowId']==packet['windowId']
checks['window_uses_frozen_scene_and_settings']=packet['sceneCheck']['settingsSha256']==state['grant']['settingsSha256'] and all(_binding(dict(state['grant']['binding'],sceneGeneration=packet['sceneCheck'][k]))==state['grant']['binding'] for k in ('before','after'))
checks['capture_finalized_reconciled']=capture['state']=='captured_unverified' and capture['finalized'] and capture['usageRecovery']['state']=='reconciled' and not capture['usageRecovery']['reasons']
checks['one_worker_one_request_one_reply']=worker['processStarts']==worker['requests']==worker['replies']==1 and worker['queueCapacity']==1 and worker['queueOverflows']==0 and worker['protocolFault'] is None
checks['exit_independently_confirmed']=worker['exitConfirmed'] is True and _process_alive(worker['processIdentity']) is False and lock_available(folder/'capture.lock') is True
checks['identity_registered_before_request']=next(i for i,e in enumerate(capture_events) if e['kind']=='capture_worker_registered')<next(i for i,e in enumerate(capture_events) if e['kind']=='capture_requested')
checks['persisted_request_exactly_matches_result']=packet['captureRequestId']==capture['request']['requestId'] and packet['workerId']==capture['worker']['workerId'] and packet['ownerInstance']==capture['ownerInstance']
checks['no_request_replay']=sum(e['kind']=='capture_requested' for e in capture_events)==1
checks['result_within_runtime_clock_deadline']=capture['request']['requestedAtMonotonic']<=capture['request']['resultReceivedAtMonotonic']<=window['runtimeDeadlineMonotonic']
checks['sensor_time_inside_checkpoint']=all(int(opened[0]['window']['openedSensorTimestampNs'])<=int(packet[k])<=int(closed[0]['closedSensorTimestampNs']) for k in ('sensorTimestampNs','depthTimestampNs'))
checks['actual_rgb_depth_dimensions']=(packet['intrinsics']['width'],packet['intrinsics']['height'],packet['depth']['width'],packet['depth']['height'])==(640,360,640,360)
checks['rgb_depth_time_pairing']=packet['sensorSkewNs']<=20000000
checks['both_body_estimates_airborne_at_target']=all(packet[k]['available'] and packet[k]['landedState']==1 and packet[k]['apiControl'] is True and math.hypot(packet[k]['pose']['x']-origin['x']-.4,packet[k]['pose']['y']-origin['y'])<=.05+1e-9 and math.sqrt(sum(x*x for x in packet[k]['linearVelocity'].values()))<=.05 for k in ('bodyEstimateBefore','bodyEstimateAfter'))
checks['async_calibration_honest']=packet['calibration']=='not_calibrated' and packet['cameraExtrinsics']['state']=='unknown' and all(packet[k]['synchronizedWithImage'] is False for k in ('bodyEstimateBefore','bodyEstimateAfter'))
checks['raw_hashes_and_metadata_exact']=sha(image)==packet['sha256'] and sha(depth)==packet['depthSha256'] and read(metadata)==packet
checks['exact_bytes_and_budget']=sum(p.stat().st_size for p in image.parent.iterdir())==packet['artifactBytes']==capture['usage']['artifactBytes']==worker['bytesObserved']<=capture['budget']['maxArtifactBytes']
checks['request_and_acceptance_cost_once']=capture['usage']['sensorFrameRequests']==capture['usage']['sensorFramesPersisted']==capture['usage']['acceptedObservations']==1 and capture['usage']['discardedObservations']==capture['usage']['partialArtifacts']==0
checks['data_does_not_claim_goal_completion']=report['missionSuccess']==packet['missionSuccess']=='unknown' and report['acceptedAsCompletionEvidence'] is False and packet['acceptedAsCompletionEvidence'] is False and packet['evidenceState']=='unknown'
checks['no_fake_mission_namespace']=packet['ownerKind']=='motion_trial' and 'missionId' not in packet and packet['runId']==run and image.parent.parent==folder/'observations'
checks['sensing_did_not_break_watchdog']=all(b['monotonicSeconds']-a['monotonicSeconds']<=.5 for a,b in zip(samples,samples[1:])) and max(e['sample']['positionSampleSkewSeconds'] for e in samples)<=.1
checks['motion_receipts_accounted_once']=len(intents)==len(returned)==state['commandsSent'] and [e['receiptId'] for e in intents]==[e['receiptId'] for e in returned]
checks['no_clamp_or_extra_motion']=all(e['poseClamp'] is False and e['action'] in ('enable','takeoff','climb','end_position_control','nudge_vertical','nudge_horizontal','brake_hold_z','stop','hover','land','disarm','release') for e in intents)
checks['no_other_capture']=len(final['missions'])==11 and len(final['events'])==383 and len(final['artifactHashes'])==96
checks['idle_no_unresolved_marker']=final['services']['executor']['phase']=='idle' and not final['services']['executor']['quarantined'] and not final['services']['runtime']['motionCapturePending'] and not list(root.glob('*unresolved*'))
# Only completed reconciliation and invalid-input rejection; no movement is submitted here.
status,_,raw=request('horizontal-observation-trials/'+run+'/reconcile-capture',{})
reconciled=json.loads(raw);save('reconcile_capture.json',reconciled)
status2,_,raw2=request('horizontal-observation-trials/'+run+'/reconcile-capture',{})
checks['reconcile_twice_is_read_only_and_idempotent']=status==status2==200 and reconciled==json.loads(raw2)==capture and raw_capture_events==(folder/'events.jsonl').read_bytes() and raw_capture_state==(folder/'state.json').read_bytes()
http_checks={}
for name,expected in [('rgb.png',packet['sha256']),('depth_planar.npy',packet['depthSha256']),('metadata.json',sha(metadata))]:
    code,kind,body=request('horizontal-observation-trials/'+run+'/artifacts/'+packet['observationId']+'/'+name)
    http_checks[name]=dict(status=code,contentType=kind,bytes=len(body),sha256=hashlib.sha256(body).hexdigest())
    checks['bff_artifact_'+name]=code==200 and hashlib.sha256(body).hexdigest()==expected
bad=dict(profileId=reference['id'],artifactSha256=reference['artifactSha256'],expectedExecutorInstance=state['grant']['binding']['executorInstance'],captureBudget=dict(maxFrames=2))
checks['invalid_budget_rejected_before_motion']=request('horizontal-observation-trials',bad)[0]==400
code,_,raw=request('horizontal-observation-trials/current')
checks['invalid_request_did_not_replace_run']=code==200 and json.loads(raw)['runId']==run
interruption=max((FOLDER/'interruption').glob('run-*/result.json'),key=lambda p:p.stat().st_mtime)
interrupted=read(interruption)
checks['actual_process_interruption_validation']=interrupted['passed'] is True
save('http_verification.json',http_checks)
metrics=dict(runId=run,durationSeconds=events[-1]['monotonicSeconds']-events[0]['monotonicSeconds'],
    maxRiseMeters=state['maxHeightMeters'],maxPositiveXMeters=max(e['sample']['position']['x']-origin['x'] for e in samples),
    checkpointX=state['horizontalStatus']['checkpoint']['position']['x']-origin['x'],
    maxTelemetryGapSeconds=max(b['monotonicSeconds']-a['monotonicSeconds'] for a,b in zip(samples,samples[1:])),
    maxReferenceReadSkewSeconds=max(e['sample']['positionSampleSkewSeconds'] for e in samples),
    imageRpcMilliseconds=packet['requestDurationNs']/1e6,rgbDepthSkewMilliseconds=packet['sensorSkewNs']/1e6,
    bodyPairOffsetsMilliseconds=[packet[k]['timestampDeltaToRgbNs']/1e6 for k in ('bodyEstimateBefore','bodyEstimateAfter')],
    depthValidFraction=packet['depth']['validFraction'],artifactBytes=packet['artifactBytes'],workerPid=worker['workerPid'],
    observationId=packet['observationId'],sensorFrames=capture['usage']['sensorFrameRequests'])
result=dict(passed=all(checks.values()),checks=checks,metrics=metrics,interruptionResult=interruption.relative_to(ROOT).as_posix())
save('preservation_and_live_audit.json',result)
print(json.dumps(result,ensure_ascii=False))
if not result['passed']:raise SystemExit(1)
