"""Separate the real failed flight, offline retirement and fresh idle scene."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys
import urllib.error
import urllib.request

HERE=Path(__file__).resolve().parent;INITIAL=HERE.parent;ROOT=INITIAL.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime.base_admission import load_profile
from autms_runtime.environment_probe import scene_process
from autms_runtime.vertical_guard import _binding
from autms_runtime.regions import load_region,region_digest

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(name,value):(HERE/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

spec=importlib.util.spec_from_file_location('snapshot',INITIAL.parent/'validation_p1_6_20261026/snapshot.py')
snapshot=importlib.util.module_from_spec(spec);spec.loader.exec_module(snapshot)
baseline=read(INITIAL/'baseline.json');final=snapshot.snapshot();save('final.json',final)
ref=read(INITIAL/'profile_reference.json');profile=load_profile(ROOT,ref['id'],ref['artifactSha256'])
report=read(INITIAL/'trial_report.json');state=report['trial'];events=report['events']
samples=[e for e in events if e['kind']=='telemetry'];intents=[e for e in events if e['kind']=='control_intent']
origin=state['grant']['origin'];last=state['lastTelemetry']
metrics=dict(maxHeightMeters=max(origin['z']-e['sample']['position']['z'] for e in samples),
    maxHorizontalDriftMeters=max(math.hypot(e['sample']['position']['x']-origin['x'],e['sample']['position']['y']-origin['y']) for e in samples),
    maxSpeedMetersPerSecond=max(e['sample']['speed'] for e in samples),
    maxTiltDegrees=max(e['sample']['tiltDeg'] for e in samples),
    maxPairSkewSeconds=max(e['positionCrosscheck']['positionSampleSkewSeconds'] for e in samples),
    maxXYReferenceDiscrepancyMeters=max(e['positionCrosscheck']['xyDiscrepancyMeters'] for e in samples),
    maxZReferenceDiscrepancyMeters=max(e['positionCrosscheck']['zDiscrepancyMeters'] for e in samples),
    durationSeconds=events[-1]['monotonicSeconds']-events[0]['monotonicSeconds'],
    telemetrySamples=len(samples),correctionPulses=sum(e['action']=='nudge_vertical' for e in intents),
    controlIntents=len(intents),actions=[e['action'] for e in intents],lastOriginalTelemetry=last)
folder=ROOT/'research/mainline_20261020/runtime_data/vertical_trials'/state['runId']
archive=folder/'scene_end_archive';retired=read(folder/'state.json');proof=read(archive/'proof.json')
retirement=read(HERE/'scene_retirement.json');repeat=read(HERE/'scene_retirement_repeat.json')
archived_events=[json.loads(line) for line in (archive/'events_before.jsonl').read_text(encoding='utf-8').splitlines()]
current_events=[json.loads(line) for line in (folder/'events.jsonl').read_text(encoding='utf-8').splitlines()]
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['final_version_0411']=all(final['services'][name]['version']=='0.4.11' for name in ('runtime','executor'))
checks['models_remain_unloaded']=all(not value['loaded'] for value in final['services']['perception']['models'].values())
checks['immutable_profile_revalidated']=profile['id']==ref['id']
checks['profile_raw_contact_not_rewritten']=profile['trialAnalysis']['fullRawResult']['status']=='blocked' and profile['groundSupport']['rawCollisionResultsRewritten'] is False
checks['margin_world_coverage']=profile['trialWorldClearance']['result']['status']=='free_sampled' and profile['trialWorldClearance']['result']['coverageComplete'] is True
checks['profile_scope_limited']=profile['executionEligible'] is False and profile['acceptedAsCompletionEvidence'] is False
checks['actual_failure_preserved']=state['state']=='quarantined' and state['reason']=='landing_not_confirmed' and state['targetReached'] is True
checks['real_height_within_trial_bound']=2.8<=metrics['maxHeightMeters']<=3 and abs(metrics['maxHeightMeters']-state['maxHeightMeters'])<1e-9
checks['drift_speed_tilt_within_bound']=metrics['maxHorizontalDriftMeters']<=.2 and metrics['maxSpeedMetersPerSecond']<=3 and metrics['maxTiltDegrees']<=15
checks['online_reference_valid']=metrics['maxPairSkewSeconds']<=.1 and metrics['maxXYReferenceDiscrepancyMeters']<=.5 and metrics['maxZReferenceDiscrepancyMeters']<=.3
checks['all_timestamps_advance']=all(int(b['sample']['sensorTimestampNs'])>int(a['sample']['sensorTimestampNs']) for a,b in zip(samples,samples[1:]))
checks['bounded_correction']=metrics['correctionPulses']==6==state['correctionPulses']
returns=[e for e in events if e['kind']=='control_returned']
checks['intent_receipts_complete']=len(intents)==len(returns)==state['commandsSent'] and [e['receiptId'] for e in intents]==[e['receiptId'] for e in returns]
checks['one_takeoff_no_failed_release']=metrics['actions'].count('takeoff')==1 and metrics['actions'].count('land')==1 and not any(e['action'] in ('disarm','release') for e in intents)
checks['only_native_registered_primitives']=all(e['action'] in ('enable','takeoff','climb','end_position_control','nudge_vertical','stop','hover','land') and e['poseClamp'] is False for e in intents)
checks['last_old_native_state_not_faked']=last['landed'] is False and last['apiControl'] is True and last['speed']==0 and abs(last['position']['z']-origin['z'])<.02
checks['old_journal_prefix_preserved']=archived_events[:len(events)]==events
checks['original_bytes_hashes_preserved']=all(sha(archive/name)==digest for name,digest in proof['sourceSha256'].items())
checks['retirement_has_no_flight_or_ground_claim']=all(proof[key] is False for key in ('controlApplied','flightControlApplied','nativeGroundVerified','apiReleaseConfirmed')) and proof['missionSuccess']=='unknown'
checks['generation_absence_and_port_recorded']=proof['sceneAbsence']['oldGenerationAbsent'] is True and proof['rpcReservation']['exclusiveBindHeld'] is True
checks['ended_scene_result_preserves_reason']=retired['state']=='interrupted_scene_ended' and retired['reason']=='landing_not_confirmed' and retired['nativeGroundVerified'] is False and retired['apiReleaseConfirmed'] is False
checks['exactly_one_retirement_event']=current_events[:-1]==archived_events and current_events[-1]['kind']=='scene_generation_retired'
checks['repeat_retirement_idempotent']=retirement['alreadyRetired'] is False and repeat['alreadyRetired'] is True and retirement['proofSha256']==repeat['proofSha256']==sha(archive/'proof.json')
new_scene=scene_process(ROOT)
current_binding=_binding(dict(state['grant']['binding'],sceneGeneration=new_scene))
checks['new_scene_not_old_evidence']=current_binding['sceneGeneration']!=state['grant']['binding']['sceneGeneration']
ex=final['services']['executor'];rt=final['services']['runtime'];t=ex['telemetry']
checks['fresh_idle_scene_grounded_released']=ex['phase']=='idle' and ex['connected'] is True and not ex['quarantined'] and t['landed'] is True and t['apiControl'] is False and t['speed']==0
checks['no_active_ownership']=final['leaseCount']==0 and not rt['maintenance'] and not ex['verticalTrialPending'] and not ex['collisionProbePending'] and rt['activeMissionId'] is None
checks['no_unresolved_markers']=not any((folder.parents[1]/name).exists() for name in ('execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','vertical_trial_unresolved.json'))
checks['only_one_trial_record']=len(list(folder.parent.glob('vertical-*')))==1
checks['no_general_flight_or_inspection_success']=rt['capabilities']['flight'] is False and report['missionSuccess']=='unknown' and report['acceptedAsCompletionEvidence'] is False
source=read(ROOT/'research/mainline_20261020/assets/liftoff_evidence'/profile['sourceLiftoff']['id']/'dossier.json')
region=load_region(ROOT,'city_spawn_low_candidate_v1')
checks['old_region_still_pending']=region['review']['state']=='pending' and region_digest(region)==source['regionDigest']
checks['final_regression_passed']=read(HERE/'checks.json')['passed'] is True

# These requests carry historical references only. Rejection must create no run.
http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
rejections={}
for route,payload in [('vertical-trials',dict(profileId=ref['id'],artifactSha256=ref['artifactSha256'],expectedExecutorInstance=ex['instanceId'])),
    ('vertical-trials/'+state['runId']+'/recover-ground',dict(expectedExecutorInstance=ex['instanceId']))]:
    req=urllib.request.Request('http://127.0.0.1:5174/api/runtime/'+route,data=json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    try:
        with http.open(req,timeout=15) as response:rejections[route]=dict(status=response.status,body=json.load(response))
    except urllib.error.HTTPError as error:rejections[route]=dict(status=error.code,body=json.loads(error.read()))
checks['old_profile_and_closed_run_refused']=all(v['status']==409 for v in rejections.values())
checks['no_run_created_by_rejections']=len(list(folder.parent.glob('vertical-*')))==1 and not (folder.parents[1]/'vertical_trial_unresolved.json').exists()
save('live_rejections.json',rejections)
save('preservation_and_live_audit.json',dict(passed=all(checks.values()),checks=checks,metrics=metrics,
    actualTrialResult='landing_not_confirmed',finalHistoricalState='interrupted_scene_ended',newScene=new_scene,
    originalMissions=len(final['missions']),originalEvents=len(final['events']),originalFiles=len(final['artifactHashes'])))
files=['autms_runtime/'+name+'.py' for name in ('base_admission','vertical_trial','vertical_trial_service','ground_recovery','scene_retirement','flight_adapter','executor','executor_server','engine','server','control_lock','idle_upgrade','executor_vertical_preflight','collision_probe_service','__init__')]
files+=['tests/'+name+'.py' for name in ('test_base_admission','test_vertical_trial','test_vertical_trial_http','test_trial_sampling','test_vertical_preflight_http','test_ground_recovery','test_ground_recovery_http','test_scene_retirement')]
save('implementation_manifest.json',{name:sha(ROOT/name) for name in files})
save('artifact_manifest.json',{str(p.relative_to(ROOT)):sha(p) for p in sorted(folder.rglob('*')) if p.is_file()})
print(json.dumps(dict(passed=all(checks.values()),checks=len(checks),failed=[key for key,value in checks.items() if not value],metrics=metrics)))
if not all(checks.values()):raise SystemExit(1)
