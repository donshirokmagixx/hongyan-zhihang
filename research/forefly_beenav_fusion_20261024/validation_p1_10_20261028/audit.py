"""Reconstruct the frozen phase report without making a new scene query."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime import liftoff_probe as probe
from autms_runtime.liftoff_policy import analyze_liftoff,compute_grid_digest
from autms_runtime.voxel_geometry import decode_binvox,query_aabb
from autms_runtime.regions import load_region,region_digest
from autms_runtime.environment_evidence import latest as latest_environment
from autms_runtime.contact_evidence import latest as latest_contact
from autms_runtime.vehicle_envelope_probe import evidence_root as envelope_root

digest=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
final=snap.snapshot();baseline=json.loads((FOLDER/'baseline.json').read_text(encoding='utf-8'))
(FOLDER/'final.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),encoding='utf-8')
record=json.loads((probe.evidence_root(ROOT)/'latest.json').read_text(encoding='utf-8'))
folder=probe.evidence_root(ROOT)/record['id'];d=json.loads((folder/'dossier.json').read_text(encoding='utf-8'))
load=lambda name:json.loads((folder/name).read_text(encoding='utf-8'))
grid=decode_binvox((folder/'scene/collision.binvox').read_bytes(),d['probe']['request'])
analysis=analyze_liftoff(grid,d['probe']['bodyAfter']['pose'],d['envelope'],load('policy_request.json'))
checks={}
for name in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+name]=baseline[name]==final[name]
checks['settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['scene_and_services_unchanged']=baseline['scene']==final['scene'] and all(baseline['services'][name]['instanceId']==final['services'][name]['instanceId'] for name in ('runtime','executor'))
checks['perception_not_restarted_or_loaded']=baseline['services']['perception']['pid']==final['services']['perception']['pid'] and all(v['loaded'] is False for v in final['services']['perception']['models'].values())
checks['dossier_digest']=digest(folder/'dossier.json')==record['artifactSha256']
checks['all_artifacts_digest']=all(digest(folder/v['file'])==v['sha256'] and (folder/v['file']).stat().st_size==v['bytes'] for v in d['artifacts'])
checks['same_actual_scene_generation']=probe.scene_process(ROOT)==d['sceneProcessIdentity']
checks['exact_envelope_reference']=json.loads((envelope_root(ROOT)/'latest.json').read_text(encoding='utf-8'))==d['sourceEnvelope']
checks['single_fixed_local_refresh']=d['usage']['voxelBuildRequests']==1 and d['probe']['request']['collectionProfile']=='ground_contact_v1' and grid['request']['resolutionMeters']==.125
checks['all_current_cells_retained']=len(grid['cellValues'])==110592 and sum(grid['cellValues'])==9306==analysis['occupiedCellsRetained']==d['usage']['occupiedCellsRetained']
checks['grid_digest_bound']=analysis['gridDigest']==compute_grid_digest(grid) and d['gridSha256']==digest(folder/'scene/collision.binvox')
checks['full_analysis_recomputed']=analysis==d['analysis']==load('analysis.json')
checks['new_model_and_margins']=d['envelope']['bodyRadiusMeters']==.75 and analysis['envelope']['xyMarginMeters']==1.5 and analysis['envelope']['zMarginMeters']==1.3
checks['three_continuous_phases']=[p['phase'] for p in analysis['phases']]==['initial_contact','liftoff','airborne'] and all(query_aabb(grid,p['sweptBounds'])==p['result'] for p in analysis['phases'])
checks['initial_and_liftoff_retained_blocked']=all(p['result']['status']=='blocked' and p['result']['occupiedIntersectionCount']==2720 and p['allowedContact']['classifiedGroundIntersections']==0 for p in analysis['phases'][:2])
checks['airborne_conditional_remainder']=analysis['handover']['riseMeters']==1.75 and analysis['phases'][2]['result']['status']=='free_sampled' and analysis['handover']['completeTakeoffPathVerified'] is False
checks['current_support_not_invented']=analysis['contactSupport']['usable'] is False and 'current_contact_support_review_missing' in analysis['missingPrerequisites']
checks['only_sampled_surface']=d['sampledSupportCandidate']['state']=='candidate' and d['sampledSupportCandidate']['terrainSurfaceIntervalNed']==dict(min=1.75,max=1.875)
checks['not_a_flight_permit']=all(analysis[k] is False for k in ('conditionalReadiness','actionEligibility','executionEligible','acceptedAsCompletionEvidence','controlApplied')) and d['executionEligible'] is False
checks['no_image_model_or_flight']=all(d['usage'][k]==0 for k in ('imageRequests','modelRequests','flightRequests'))
checks['no_full_scene_hash']=d['fullDeploymentRehashed'] is False
checks['registered_region_not_changed']=region_digest(load_region(ROOT,'city_spawn_low_candidate_v1'))==d['regionDigest']
checks['historical_environment_not_rebound']=latest_environment(ROOT)['evidence']['artifactSha256']=='2d8863c383e8c57e86d3c7ea61534c1bccea42ff9a86c425c9920a2cd9d0ec26'
checks['historical_contact_not_rebound']=latest_contact(ROOT)['evidence']['artifactSha256']=='ff0183917ade226dc2f272c1b891022e461a6c8edf3546ac62018e5dc99c984e'
rt=final['services']['runtime'];ex=final['services']['executor'];tel=ex['telemetry']
checks['grounded_stationary_released']=ex['phase']=='idle' and tel['landed'] is True and tel['apiControl'] is False and tel['speed']==0
checks['ownership_and_maintenance_clear']=not rt['maintenance'] and final['leaseCount']==0 and rt['activeMissionId'] is None and rt['activeCameraJobId'] is None and ex['diagnosticId'] is None and not rt['captureRecoveryPending'] and not rt['surveyPending']
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks['original_windows_privilege_case_passed']=permission['passed'] is True and not permission['skipped'] and all(digest(ROOT/name)==sha for name,sha in permission['sourceSha256'].items())
result=dict(passed=all(checks.values()),checks=checks,recordId=record['id'],artifactSha256=record['artifactSha256'],
    missionCount=len(final['missions']),eventCount=len(final['events']),sourceFilesPreserved=len(final['artifactHashes']))
(FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
files=['autms_runtime/liftoff_policy.py','autms_runtime/liftoff_probe.py','tests/test_liftoff_policy.py','tests/test_liftoff_probe.py','scripts/verify_windows_symlink.py']
(FOLDER/'implementation_manifest.json').write_text(json.dumps({name:digest(ROOT/name) for name in files},indent=2),encoding='utf-8')
print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v])))
if not result['passed']:raise SystemExit(1)
