"""Recompute actual trajectory, control accounting and record preservation."""
import hashlib
import json
import math
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
RUN=FOLDER/'conservative_0414'
from autms_runtime.horizontal_admission import load_profile
from snapshot import snapshot

def read(path):return json.loads(path.read_text(encoding='utf-8'))
def sha(path):return hashlib.sha256(path.read_bytes()).hexdigest()
def save(name,value):(FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

baseline=read(RUN/'baseline.json');final=snapshot();save('final.json',final)
report=read(RUN/'trial_report.json');state=report['trial'];events=report['events'];origin=state['grant']['origin']
samples=[e for e in events if e['kind'] in ('telemetry','horizontal_telemetry')]
horizontal=[e for e in samples if e['kind']=='horizontal_telemetry']
raw_samples=samples;unique={}
for e in samples:
    stamp=e['sample']['sensorTimestampNs']
    if stamp in unique and unique[stamp]['sample']!=e['sample']:raise ValueError('One sensor timestamp has inconsistent observations')
    unique.setdefault(stamp,e)
samples=list(unique.values())
intents=[e for e in events if e['kind']=='control_intent'];returns=[e for e in events if e['kind']=='control_returned']
reference=read(RUN/'horizontal_reference.json');profile=load_profile(ROOT,reference['id'],reference['artifactSha256'])
handoff=next(e for e in events if e['kind']=='horizontal_handoff')
checkpoint=state['horizontalStatus']['checkpoint']
actions=[e['action'] for e in intents]
metrics=dict(runId=state['runId'],outcome=state['state'],
    durationSeconds=events[-1]['monotonicSeconds']-events[0]['monotonicSeconds'],
    maxRiseMeters=max(origin['z']-e['sample']['position']['z'] for e in samples),
    maxPositiveXMeters=max(e['sample']['position']['x']-origin['x'] for e in samples),
    maxAbsYMeters=max(abs(e['sample']['position']['y']-origin['y']) for e in samples),
    horizontalMaxSpeed=max(e['sample']['speed'] for e in horizontal),
    maxTelemetryGapSeconds=max(b['monotonicSeconds']-a['monotonicSeconds'] for a,b in zip(samples,samples[1:])),
    firstWorkerSeconds=samples[0]['monotonicSeconds']-events[0]['monotonicSeconds'],
    samples=len(samples),horizontalSamples=len(horizontal),controlIntents=len(intents),
    outboundPulses=sum(e['action']=='nudge_horizontal' and e['parameters']['direction']==1 for e in intents),
    returnPulses=sum(e['action']=='nudge_horizontal' and e['parameters']['direction']==-1 for e in intents),
    checkpointPosition=checkpoint['position'],
    homeReturnPosition=horizontal[-1]['sample']['position'],finalPosition=state['lastTelemetry']['position'])
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['prior_archives_unchanged']=all((ROOT/p).is_file() and sha(ROOT/p)==v for p,v in baseline['previousArchiveHashes'].items())
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['scene_not_restarted_by_upgrade']=baseline['scene']==final['scene']
checks['perception_preserved_unloaded']=baseline['services']['perception']['pid']==final['services']['perception']['pid'] and all(not v['loaded'] for v in final['services']['perception']['models'].values())
checks['runtime_executor_0414']=all(final['services'][k]['version']=='0.4.14' for k in ('runtime','executor'))
checks['regression_passed']=read(RUN/'checks.json')['passed'] is True
checks['tested_source_unchanged']=all(sha(ROOT/p)==v for p,v in read(RUN/'implementation_manifest.json').items())
checks['first_failed_run_preserved']=all((ROOT/p).is_file() and sha(ROOT/p)==v for p,v in read(FOLDER/'fixed_0414/baseline.json')['previousArchiveHashes'].items())
failed=read(FOLDER/'trial_final.json')
checks['failed_run_not_relabelled']=failed['state']=='failed_landed' and failed['reason']=='ValueError: Invalid hold altitude' and failed['lastTelemetry']['landed'] and not failed['lastTelemetry']['apiControl']
retired=read(FOLDER/'fixed_0414/retirement_report.json')
checks['second_failure_retired_without_fake_ground']=retired['state']=='interrupted_scene_ended' and retired['nativeGroundVerified'] is False and retired['apiReleaseConfirmed'] is False and retired['proof']['originalReason']=='checkpoint_drift_after_stop'
checks['retirement_repeat_idempotent']=read(FOLDER/'fixed_0414/retirement_repeat.json')['alreadyRetired'] is True
third=read(FOLDER/'brake_0414/retirement_report.json')
checks['third_failure_preserved_without_fake_ground']=third['state']=='interrupted_scene_ended' and third['nativeGroundVerified'] is False and third['apiReleaseConfirmed'] is False and third['proof']['originalReason']=='checkpoint_drift_after_stop'
checks['third_retirement_repeat_idempotent']=read(FOLDER/'brake_0414/retirement_repeat.json')['alreadyRetired'] is True
checks['immutable_profile_rebuilt']=state['horizontalAuthorization']['reference']==dict(id=reference['id'],artifactSha256=reference['artifactSha256'])
checks['full_path_and_volume_clear']=profile['pathCheck']['geometryState']=='clear' and all(e['fullSegmentChecked'] and e['result']['coverageComplete'] and e['result']['status']=='free_sampled' for e in profile['sweptVoxelQueries'])
checks['raw_occupancy_not_masked']=profile['rawOccupancyMasked'] is False and profile['rawWorldOccupiedCellsRetained']>0
checks['nominal_route_exactly_fixed']=profile['horizontalOffsetMeters']==.4 and len(profile['airborneRoute'])==3
checks['trial_passed']=state['state']=='passed' and state['reason'] is None and state['horizontalCompleted'] is True
archive=ROOT/'research/mainline_20261020/runtime_data/vertical_trials'/state['runId']
checks['live_archive_matches_report']=read(archive/'state.json')==state and [json.loads(line) for line in (archive/'events.jsonl').read_text(encoding='utf-8').splitlines()]==events
checks['visited_is_not_visual_completion']=checkpoint['state']=='visited' and checkpoint['evidenceState']=='not_collected' and report['missionSuccess']=='unknown' and report['acceptedAsCompletionEvidence'] is False
checks['original_home_retained']=state['grant']['origin']==profile['origin'] and handoff['originalHomeRetained'] is True
checks['height_and_offset_observed']=2.8<=metrics['maxRiseMeters']<=3 and .35<=metrics['maxPositiveXMeters']<=.55
checks['dual_pose_horizontal_bounds']=all(all(-.15-1e-9<=e['sample'][p]['x']-origin['x']<=.55+1e-9 and abs(e['sample'][p]['y']-origin['y'])<=.15+1e-9 and 2.6-1e-9<=origin['z']-e['sample'][p]['z']<=3+1e-9 for p in ('position','referencePosition')) for e in horizontal)
checks['horizontal_speed_tilt_bounded']=all(e['sample']['speed']<=.5 and e['sample']['tiltDeg']<=15 for e in horizontal)
checks['sampling_progress_and_deadlines']=metrics['firstWorkerSeconds']<=.5 and metrics['maxTelemetryGapSeconds']<=.5 and all(int(b['sample']['sensorTimestampNs'])>int(a['sample']['sensorTimestampNs']) for a,b in zip(samples,samples[1:]))
checks['reference_pairing_bounded']=all(e['positionCrosscheck']['xyDiscrepancyMeters']<=.5 and e['positionCrosscheck']['zDiscrepancyMeters']<=.3 and e['sample']['positionSampleSkewSeconds']<=.1 for e in samples)
checks['all_intents_returned_once']=len(intents)==len(returns)==state['commandsSent'] and [e['receiptId'] for e in intents]==[e['receiptId'] for e in returns] and len(set(e['receiptId'] for e in intents))==len(intents)
checks['finite_pulses_both_directions']=0<metrics['outboundPulses']<=30 and 0<metrics['returnPulses']<=30
checks['fixed_horizontal_params']=all(e['parameters']==dict(direction=e['parameters']['direction'],hold_z=state['horizontalAnchorZ']) and type(e['parameters']['direction']) is int and e['parameters']['direction'] in (-1,1) for e in intents if e['action']=='nudge_horizontal')
checks['fixed_native_pulse_receipts']=all(e['response']['velocityXYNed'] in ([.08,0.],[-.08,0.]) and e['response']['durationSeconds']==.2 for e in returns if e['action']=='nudge_horizontal')
checks['no_pose_clamp']=all(e['poseClamp'] is False for e in intents)
checks['one_takeoff_land_release']=all(actions.count(a)==1 for a in ('enable','takeoff','climb','land','disarm','release'))
checks['home_stopped_before_handoff']=handoff['stage']['stopConfirmed'] and handoff['stage']['handoffReady'] and all(math.hypot(horizontal[-1]['sample'][p]['x']-origin['x'],horizontal[-1]['sample'][p]['y']-origin['y'])<=.05+1e-9 for p in ('position','referencePosition'))
checks['landing_after_handoff']=next(i for i,e in enumerate(events) if e['kind']=='horizontal_handoff')<next(i for i,e in enumerate(events) if e['kind']=='control_intent' and e['action']=='land')
checks['new_brake_receipt_after_handoff']=any(e['kind']=='control_intent' and e['action']=='brake_hold_z' for e in events[events.index(handoff)+1:] if e['monotonicSeconds']<=next(r['monotonicSeconds'] for r in intents if r['action']=='land'))
moving=actions[actions.index('nudge_horizontal'):actions.index('land')]
checks['no_hover_overrides_finite_horizontal_brake']=all(a in ('nudge_horizontal','brake_hold_z') for a in moving)
checks['finite_brake_native_params']=all(e['response']['velocityXYNed']==[0.,0.] and e['response']['holdZ']==state['horizontalAnchorZ'] and e['response']['durationSeconds']==4. for e in returns if e['action']=='brake_hold_z')
checks['native_ground_api_release']=state['lastTelemetry']['landed'] is True and state['lastTelemetry']['apiControl'] is False and state['apiReleaseConfirmed'] and state['groundStopConfirmed']
ex=final['services']['executor'];health=final['services']['runtime']
checks['idle_no_unresolved_ownership']=ex['phase']=='idle' and not ex['quarantined'] and not ex['verticalTrialPending'] and not list((ROOT/'research/mainline_20261020/runtime_data').glob('*unresolved*')) and not health['maintenance']
checks['general_flight_not_opened']=ex['generalFlightEnabled'] is False and health['capabilities']['flight'] is False
checks['no_extra_mission_or_capture']=len(final['missions'])==11 and len(final['events'])==383 and len(final['artifactHashes'])==96
result=dict(passed=all(checks.values()),checks=checks,metrics=metrics)
save('preservation_and_live_audit.json',result)
print(json.dumps(result,ensure_ascii=False))
if not result['passed']:raise SystemExit(1)
