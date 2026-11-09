"""Recompute the successful native trial and verify both prior failures remain."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.base_admission import load_profile
from autms_runtime.environment_probe import scene_process
from autms_runtime.regions import load_region,region_digest
from autms_runtime.vertical_guard import _binding

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(name,value):(FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snapshot=importlib.util.module_from_spec(spec);spec.loader.exec_module(snapshot)
baseline=read(FOLDER/'baseline.json');final=snapshot.snapshot();save('final.json',final)
run=FOLDER/'verified_0413';report=read(run/'trial_report.json');state=report['trial'];events=report['events']
samples=[e for e in events if e['kind']=='telemetry'];intents=[e for e in events if e['kind']=='control_intent']
returns=[e for e in events if e['kind']=='control_returned'];origin=state['grant']['origin']
ref=read(run/'profile_reference.json');profile=load_profile(ROOT,ref['id'],ref['artifactSha256'])
metrics=dict(maxHeightMeters=max(origin['z']-e['sample']['position']['z'] for e in samples),
    maxHorizontalDriftMeters=max(math.hypot(e['sample']['position']['x']-origin['x'],e['sample']['position']['y']-origin['y']) for e in samples),
    maxSpeedMetersPerSecond=max(e['sample']['speed'] for e in samples),maxTiltDegrees=max(e['sample']['tiltDeg'] for e in samples),
    maxPairSkewSeconds=max(e['sample']['positionSampleSkewSeconds'] for e in samples),
    maxXYReferenceDiscrepancyMeters=max(e['positionCrosscheck']['xyDiscrepancyMeters'] for e in samples),
    maxZReferenceDiscrepancyMeters=max(e['positionCrosscheck']['zDiscrepancyMeters'] for e in samples),
    maxTelemetryGapSeconds=max(b['monotonicSeconds']-a['monotonicSeconds'] for a,b in zip(samples,samples[1:])),
    firstWorkerObservationSeconds=samples[0]['monotonicSeconds']-events[0]['monotonicSeconds'],
    durationSeconds=events[-1]['monotonicSeconds']-events[0]['monotonicSeconds'],
    telemetrySamples=len(samples),controlIntents=len(intents),correctionPulses=sum(e['action']=='nudge_vertical' for e in intents),
    actions=[e['action'] for e in intents])
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['previous_immutable_archives_unchanged']=all((ROOT/p).is_file() and sha(ROOT/p)==digest for p,digest in baseline['previousArchiveHashes'].items())
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['scene_generation_preserved']=baseline['scene']==final['scene']
checks['perception_preserved_unloaded']=baseline['services']['perception']['pid']==final['services']['perception']['pid'] and all(not v['loaded'] for v in final['services']['perception']['models'].values())
checks['live_0413']=all(final['services'][n]['version']=='0.4.13' for n in ('runtime','executor'))
manifest=read(FOLDER/'fix_0413/implementation_manifest.json')
checks['tested_source_hashes_unchanged']=all(sha(ROOT/p)==digest for p,digest in manifest.items())
checks['regression_passed']=read(FOLDER/'fix_0413/checks.json')['passed'] is True
checks['profile_revalidated']=profile['id']==ref['id'] and state['grant']['profileReference']==dict(id=ref['id'],artifactSha256=ref['artifactSha256'])
checks['raw_contact_kept_blocked']=profile['trialAnalysis']['fullRawResult']['status']=='blocked' and profile['groundSupport']['rawCollisionResultsRewritten'] is False
checks['complete_margin_world_coverage']=profile['trialWorldClearance']['result']['status']=='free_sampled' and profile['trialWorldClearance']['result']['coverageComplete'] is True
checks['profile_not_general_or_task_permit']=not profile['executionEligible'] and not profile['acceptedAsCompletionEvidence'] and report['missionSuccess']=='unknown' and report['acceptedAsCompletionEvidence'] is False
checks['native_trial_passed']=state['state']=='passed' and state['reason'] is None and state['targetReached'] is True
checks['height_recomputed_within_contract']=2.8<=metrics['maxHeightMeters']<=3 and abs(metrics['maxHeightMeters']-state['maxHeightMeters'])<1e-9
checks['drift_speed_tilt_in_bounds']=metrics['maxHorizontalDriftMeters']<=.2 and metrics['maxSpeedMetersPerSecond']<=3 and metrics['maxTiltDegrees']<=15
checks['position_crosscheck_in_bounds']=metrics['maxXYReferenceDiscrepancyMeters']<=.5 and metrics['maxZReferenceDiscrepancyMeters']<=.3 and metrics['maxPairSkewSeconds']<=.1
checks['worker_wakeup_before_deadline']=0<=metrics['firstWorkerObservationSeconds']<=.5 and metrics['maxTelemetryGapSeconds']<=.5
checks['sensor_timestamps_advance']=all(int(b['sample']['sensorTimestampNs'])>int(a['sample']['sensorTimestampNs']) for a,b in zip(samples,samples[1:]))
checks['no_guard_quarantine_or_expiry']=all(e['guard']['state']!='quarantined' and not e['guard']['heartbeatExpired'] for e in samples)
checks['all_control_receipts_bound']=len(intents)==len(returns)==state['commandsSent'] and [e['receiptId'] for e in intents]==[e['receiptId'] for e in returns]
checks['registered_primitives_only']=all(e['action'] in ('enable','takeoff','climb','end_position_control','nudge_vertical','stop','hover','land','disarm','release') and e['poseClamp'] is False for e in intents)
checks['one_takeoff_land_disarm_release']=all(metrics['actions'].count(action)==1 for action in ('enable','takeoff','climb','land','disarm','release'))
checks['correct_target_and_bounded_pulses']=all(e['parameters']==dict(z=origin['z']-3) for e in intents if e['action']=='climb') and metrics['correctionPulses']==state['correctionPulses']<=20
pulse=[e for e in returns if e['action']=='nudge_vertical']
checks['fixed_zero_horizontal_pulses']=all(e['response']['velocityNed']==[0.,0.,-.2] and e['response']['durationSeconds']==.2 for e in pulse)
candidate=state['contactSupportCandidate'];collision=candidate['collisionEvent']
checks['native_timestamp_contact_bound']=candidate['state']=='qualified' and collision['eventAccepted'] and int(collision['timestampNs'])>int(collision['previousAcceptedTimestampNs']) and 0<=collision['ageSeconds']<=2
checks['continuous_support_and_stop_confirmed']=candidate['qualificationStableSeconds']>=1 and state['groundStopConfirmed'] is True and candidate['maxDisplacementMeters']<=.02 and candidate['maxReferenceDisplacementMeters']<=.02
checks['native_ground_wait_not_faked']=state['groundSupport']['nativeLanded'] is False and state['lastTelemetry']['landed'] is True
checks['native_state_after_disarm_before_release']=any(e['state']=='confirming_ground' and e['sample']['landed'] is True and e['sample']['apiControl'] is True for e in samples)
checks['actual_api_release_confirmed']=state['apiReleaseConfirmed'] is True and state['lastTelemetry']['apiControl'] is False and state['guardStatus']['releaseEligible'] is True
current_scene=_binding(dict(state['grant']['binding'],sceneGeneration=scene_process(ROOT)))['sceneGeneration']
checks['same_scene_and_executor_binding']=current_scene==state['grant']['binding']['sceneGeneration'] and state['grant']['binding']['executorInstance']==final['services']['executor']['instanceId']
data=ROOT/'research/mainline_20261020/runtime_data'

for label,location,rid,reason,basis in (
    ('never_airborne',FOLDER,'vertical-209d9549d0ac4963b2b7ffb6affbf8b2','telemetry_receive_timeout','continuous_native_ground_without_takeoff'),
    ('missed_hit_flag',FOLDER/'verified_0412','vertical-ffd41236e1564b81a1e2a46cf08ffc59','landing_not_confirmed','archived_fresh_landing_contact')):
    initial=read(location/'trial_report.json');folder=data/'vertical_trials'/rid;ended=read(folder/'state.json')
    lines=(folder/'events.jsonl').read_bytes().splitlines(keepends=True);rows=[json.loads(line) for line in lines]
    index=next(i for i,e in enumerate(rows) if e['kind']=='ground_recovery_requested');proof=rows[index]['proof']
    following=[e['action'] for e in rows[index+1:] if e['kind']=='control_intent']
    checks[label+'_failure_preserved']=initial['trial']['state']=='quarantined' and initial['trial']['reason']==reason and ended['reason']==reason and ended['state']=='interrupted_landed'
    checks[label+'_recovery_archive_hash_bound']=hashlib.sha256(b''.join(lines[:index])).hexdigest()==proof['archiveReference']['sha256']
    checks[label+'_only_ground_recovery_actions']=following==['stop','hover','disarm','release'] and ended['groundRecovery']['oldFlightLeaseRevived'] is False and ended['lastTelemetry']['landed'] and not ended['lastTelemetry']['apiControl']
    checks[label+'_explicit_support_basis']=proof['supportBasis']==basis
    if label=='missed_hit_flag':
        detail=proof['nativeCollisionObservation']
        checks['false_hit_flag_never_rewritten']=detail['originalHasCollided'] is False and detail['collisionFlagRewritten'] is False and int(detail['currentTimestampNs'])>int(detail['previousTimestampNs']) and 0<=detail['ageSeconds']<=2

ex=final['services']['executor'];rt=final['services']['runtime'];t=ex['telemetry']
checks['final_idle_grounded_released']=ex['connected'] and ex['phase']=='idle' and not ex['quarantined'] and t['landed'] and not t['apiControl'] and t['speed']==0
checks['no_pending_ownership']=final['leaseCount']==0 and not rt['maintenance'] and not ex['verticalTrialPending'] and not ex['collisionProbePending'] and rt['activeMissionId'] is None
checks['all_unresolved_markers_clear']=not any((data/name).exists() for name in ('execution_unresolved.json','camera_unresolved.json','collision_probe_unresolved.json','vertical_trial_unresolved.json'))
checks['only_three_new_trial_records']=len(list((data/'vertical_trials').glob('vertical-*')))==4
source=read(ROOT/'research/mainline_20261020/assets/liftoff_evidence'/profile['sourceLiftoff']['id']/'dossier.json')
region=load_region(ROOT,'city_spawn_low_candidate_v1')
checks['old_region_not_promoted']=region['review']['state']=='pending' and region_digest(region)==source['regionDigest']
capture=read(run/'operator_capture.json')
checks['real_operator_capture_bound']=capture['captured'] is True and capture['runId']==state['runId'] and capture['window']['foregroundIsScene'] is True and capture['acceptedAsCompletionEvidence'] is False and sha(run/'airborne_display.png')==sha(Path(capture['path']))
result=dict(passed=all(checks.values()),checks=checks,metrics=metrics,successfulRun=state['runId'],profile=ref,
    originalMissions=len(final['missions']),originalEvents=len(final['events']),originalImages=len(final['artifactHashes']),previousArchives=len(baseline['previousArchiveHashes']))
save('preservation_and_live_audit.json',result)
save('artifact_manifest.json',{str(p.relative_to(ROOT)):sha(p) for branch in (data/'vertical_trials'/state['runId'],run) for p in sorted(branch.rglob('*')) if p.is_file()})
print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v],metrics=metrics)))
if not result['passed']:raise SystemExit(1)
