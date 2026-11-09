"""Offline causal-difference reconstruction and final read-only project audit."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime.attribution_geometry import analyze_attribution
from autms_runtime.contact_geometry import analyze_contact
from autms_runtime.voxel_geometry import decode_binvox
from autms_runtime.regions import load_region,region_digest
from autms_runtime.environment_probe import scene_process

digest=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
baseline=json.loads((FOLDER/'baseline.json').read_text(encoding='utf-8'));final=snap.snapshot()
(FOLDER/'final.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),encoding='utf-8')
result=json.loads((FOLDER/'live_result.json').read_text(encoding='utf-8'))
d=result['evidence'];job=result['job'];folder=ROOT/'research/mainline_20261020/runtime_data/collision_probes'/job['jobId']
grids=[decode_binvox((folder/name).read_bytes(),job['spec']['request']) for name in ('A1.binvox','B.binvox','A2.binvox')]
analysis=analyze_attribution(*grids,job['origin'])
env=dict(bodyRadiusMeters=.75,localizationXYMeters=.5,localizationZMeters=.3,safetyMeters=.25,reviewState='provisional')
target=dict(job['origin'],z=job['origin']['z']-3.)
before=analyze_contact(grids[0],job['origin'],env,target)
after=analyze_contact(grids[1],job['origin'],env,target)
comparison=dict(beforeHandover=before['handoverSuggestion']['minimumTestedRiseMeters'],
    backgroundHandover=after['handoverSuggestion']['minimumTestedRiseMeters'],
    scope='matched paused-state geometry comparison; no flight altitude claim',
    completeTakeoffPathVerified=False)
(FOLDER/'matched_comparison.json').write_text(json.dumps(comparison,indent=2),encoding='utf-8')
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['scene_generation_preserved']=baseline['scene']==final['scene']
checks['perception_preserved_unloaded']=baseline['services']['perception']['pid']==final['services']['perception']['pid'] and all(v['loaded'] is False for v in final['services']['perception']['models'].values())
checks['version_0410']=all(final['services'][name]['version']=='0.4.10' for name in ('runtime','executor'))
checks['own_scene_identity_bound']=scene_process(ROOT)==job['spec']['sceneProcessIdentity']
checks['dossier_digest_bound']=digest(folder/'dossier.json')==result['artifactSha256']
checks['all_artifacts_retained']=all(digest(folder/item['file'])==item['sha256'] and (folder/item['file']).stat().st_size==item['bytes'] for item in d['artifacts'])
checks['analysis_independently_recomputed']=analysis==d['analysis']
checks['three_same_lattice_snapshots']=all(len(g['cellValues'])==110592 for g in grids)
checks['on_off_on_counts']=analysis['occupiedCellsRetained']==dict(before=9306,excluded=9086,restored=9306)
checks['exact_restoration']=grids[0]['cellValues']==grids[2]['cellValues'] and analysis['beforeEqualsRestored']
checks['background_subset']=analysis['excludedIsSubset'] and analysis['excludedNewOccupiedCells']['count']==0
checks['220_actor_dependent_cells']=analysis['selfOnlyDifference']['count']==220 and analysis['outsideBodyDifference']['count']==0
checks['448_background_cells_not_masked']=analysis['backgroundWorldWithinBodyEnvelope']['count']==448
checks['complete_contact_still_raw_blocked']=analysis['backgroundInitial']['result']['status']=='blocked' and analysis['backgroundFullCorridor']['result']['status']=='blocked' and analysis['rawCollisionResultsRewritten'] is False
checks['simulation_review_material_ready']=analysis['simulationScopedReviewReady'] is True and not analysis['blockingReasons']
checks['support_interval_preserved']=analysis['backgroundGroundCandidate']['terrainSurfaceIntervalNed']==dict(min=1.75,max=1.875)
checks['matched_handover_improved']=comparison['beforeHandover']==1.75 and comparison['backgroundHandover']==1.25
events=[json.loads(line) for line in (folder/'journal.jsonl').read_text(encoding='utf-8').splitlines()]
writes=[(e['operation'],e['args'][-1]) for e in events if e['event']=='intent' and e['operation'] in ('pause','set_actor_collision')]
checks['four_ordered_state_writes']=writes==[('pause',True),('set_actor_collision',False),('set_actor_collision',True),('pause',False)] and job['simulationStateWrites']==4
checks['no_flight_calls']=all(e.get('operation') not in ('enable','takeoff','climb','land','disarm','release','simSetVehiclePose','reset') for e in events)
checks['three_voxel_requests']=job['voxelRequests']==3
checks['collision_confirmed_before_resume']=any(e['event']=='returned' and e.get('operation')=='collision_enabled' and e.get('receipt') is True for e in events)
checks['pause_resume_confirmed']=next(e for e in reversed(events) if e.get('operation')=='is_paused' and e['event']=='returned')['receipt'] is False
checks['worker_restoration_success']=job['state']=='succeeded' and job['restorationVerified'] is True
checks['mutations_honestly_labelled']=d['simulationStateApplied'] is True and d['controlApplied'] is True and d['flightControlApplied'] is False
checks['no_clearance_or_completion']=d['executionEligible'] is False and d['acceptedAsCompletionEvidence'] is False
rt=final['services']['runtime'];ex=final['services']['executor'];t=ex['telemetry']
checks['final_grounded_stationary_released']=ex['phase']=='idle' and not ex['quarantined'] and t['landed'] is True and t['apiControl'] is False and t['speed']==0
checks['all_ownership_clear']=final['leaseCount']==0 and not rt['maintenance'] and not ex['collisionProbePending'] and rt['activeMissionId'] is None and ex['diagnosticId'] is None
checks['no_unresolved_marker']=not (folder.parents[1]/'collision_probe_unresolved.json').exists()
checks['native_time_resumed']=int(t['sensorTimestampNs'])>int(baseline['services']['executor']['telemetry']['sensorTimestampNs'])
region=load_region(ROOT,'city_spawn_low_candidate_v1')
source=json.loads((ROOT/'research/mainline_20261020/assets/liftoff_evidence'/d['submission']['sourceEvidence']['id']/'dossier.json').read_text(encoding='utf-8'))
checks['registered_region_not_promoted']=region_digest(region)==source['regionDigest'] and region['review']['state']=='pending'
test=json.loads((FOLDER/'checks.json').read_text(encoding='utf-8'))
checks['checks_passed']=test['passed'] is True
audit=dict(passed=all(checks.values()),checks=checks,jobId=job['jobId'],dossierSha256=result['artifactSha256'],
    sourceFilesPreserved=len(final['artifactHashes']),missionCount=len(final['missions']),eventCount=len(final['events']))
(FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(audit,ensure_ascii=False,indent=2),encoding='utf-8')
files=['autms_runtime/'+name+'.py' for name in ('attribution_geometry','collision_probe_job','collision_probe_adapter','collision_probe_service','port_identity','environment_probe','executor','executor_server','engine','server','control_lock','idle_upgrade','executor_vertical_preflight','__init__')]
files+=['tests/'+name+'.py' for name in ('test_attribution_geometry','test_collision_probe_job','test_collision_probe_integration','test_port_identity')]
(FOLDER/'implementation_manifest.json').write_text(json.dumps({name:digest(ROOT/name) for name in files},indent=2),encoding='utf-8')
print(json.dumps(dict(passed=audit['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v])))
if not audit['passed']:raise SystemExit(1)
