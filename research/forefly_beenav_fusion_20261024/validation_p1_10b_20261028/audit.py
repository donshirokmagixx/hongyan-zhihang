"""Read-only final audit of preflight reports, service identities and old data."""
import hashlib
import importlib.util
import json
from pathlib import Path
import sys
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime.vertical_preflight import load_liftoff_evidence
from autms_runtime.liftoff_probe import evidence_root
from autms_runtime.regions import load_region,region_digest
from autms_runtime.environment_evidence import latest as environment_latest
from autms_runtime.contact_evidence import latest as contact_latest
from autms_runtime.environment_probe import scene_process

digest=lambda path:hashlib.sha256(path.read_bytes()).hexdigest()
spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
before=json.loads((FOLDER/'baseline.json').read_text(encoding='utf-8'));after=snap.snapshot()
(FOLDER/'final.json').write_text(json.dumps(after,ensure_ascii=False,indent=2),encoding='utf-8')
live=json.loads((FOLDER/'live_preflight.json').read_text(encoding='utf-8'))
fresh=load_liftoff_evidence(ROOT,live['freshEvidence']['id'],live['freshEvidence']['artifactSha256'])
stale=load_liftoff_evidence(ROOT,live['oldEvidence']['id'],live['oldEvidence']['artifactSha256'])
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=before[key]==after[key]
checks['global_settings_preserved']=before['globalSettingsSha256']==after['globalSettingsSha256']
checks['scene_process_preserved']=before['scene']==after['scene']
checks['perception_preserved_unloaded']=before['services']['perception']['pid']==after['services']['perception']['pid'] and all(v['loaded'] is False for v in after['services']['perception']['models'].values())
rt=after['services']['runtime'];ex=after['services']['executor'];tel=ex['telemetry']
checks['upgrade_048_to_049']=all(before['services'][n]['version']=='0.4.8' and after['services'][n]['version']=='0.4.9' for n in ('runtime','executor'))
checks['new_owned_instances']=all(before['services'][n]['instanceId']!=after['services'][n]['instanceId'] for n in ('runtime','executor'))
checks['idle_ground_api_released']=ex['phase']=='idle' and tel['landed'] is True and tel['apiControl'] is False and tel['speed']==0
checks['no_ownership_pending_or_maintenance']=after['leaseCount']==0 and not rt['maintenance'] and not rt['verticalPreflightPending'] and not ex['verticalPreflightPending'] and rt['activeMissionId'] is None and ex['diagnosticId'] is None and not rt['captureRecoveryPending'] and not rt['surveyPending']
checks['flight_remains_disabled']=rt['capabilities']['flight'] is False and ex['generalFlightEnabled'] is False
checks['preflight_capability_on']=rt['capabilities']['verticalPreflight'] is True
checks['bff_live_passed']=live['passed'] is True
checks['old_evidence_stale_and_restarted_rejected']=live['stale']['status']==200 and live['stale']['report']['liveChecks']['observationFresh'] is False and live['stale']['report']['liveChecks']['evidenceExecutorInstanceMatches'] is False
report=live['fresh']['report']
checks['fresh_live_checks_passed']=all(v for name,v in report['liveChecks'].items() if name!='sourceEnvelopeReviewed')
checks['fresh_age_under_5_seconds']=0<=report['observationAgeSeconds']<=5 and 0<=report['telemetryCacheAgeSeconds']<=1
checks['review_blockers_retained']=report['state']=='blocked' and report['sourceMissingPrerequisites']==fresh['analysis']['missingPrerequisites'] and set(report['sourceMissingPrerequisites']).issubset(report['blockReasons'])
checks['no_client_state_override']=live['malformed']['status']==400
checks['reports_persisted_and_bound']=all(digest(ROOT/'research/mainline_20261020/runtime_data/vertical_preflights'/(v['report']['reportId']+'.json'))==v['report']['reportSha256'] for v in (live['stale'],live['fresh']))
checks['two_immutable_reports']=len(list((ROOT/'research/mainline_20261020/runtime_data/vertical_preflights').glob('*.json')))==2
checks['no_motion_lease_or_completion']=all(all(v['report'][k] is False for k in ('actionGranted','executionEligible','acceptedAsCompletionEvidence','controlApplied','controlLeaseCreated','motionQueued')) and v['report']['commandsSent']==0 for v in (live['stale'],live['fresh']))
checks['fresh_source_same_executor_and_scene']=fresh['dossier']['serviceInstances']['executor']==ex['instanceId'] and fresh['dossier']['sceneProcessIdentity']==scene_process(ROOT)
checks['current_local_refresh_only']=fresh['dossier']['usage']['voxelBuildRequests']==1 and fresh['dossier']['fullDeploymentRehashed'] is False and all(fresh['dossier']['usage'][name]==0 for name in ('imageRequests','modelRequests','flightRequests'))
checks['exact_settings_bytes_in_new_probe']=fresh['dossier']['probe']['settingsSha256']==digest(evidence_root(ROOT)/live['freshEvidence']['id']/'scene/settings.json')
checks['legacy_settings_bytes_preserved']=digest(evidence_root(ROOT)/live['oldEvidence']['id']/'dossier.json')==live['oldEvidence']['artifactSha256']
checks['registered_region_not_promoted']=region_digest(load_region(ROOT,'city_spawn_low_candidate_v1'))==fresh['dossier']['regionDigest'] and load_region(ROOT,'city_spawn_low_candidate_v1')['review']['state']=='pending'
checks['old_environment_and_contact_preserved']=environment_latest(ROOT)['evidence']['artifactSha256']=='2d8863c383e8c57e86d3c7ea61534c1bccea42ff9a86c425c9920a2cd9d0ec26' and contact_latest(ROOT)['evidence']['artifactSha256']=='ff0183917ade226dc2f272c1b891022e461a6c8edf3546ac62018e5dc99c984e'
permission=json.loads((FOLDER.parent/'validation_p1_9_20261028/windows_symlink_permission/result.json').read_text(encoding='utf-8'))
checks['windows_original_test_still_valid']=permission['passed'] is True and not permission['skipped'] and all(digest(ROOT/name)==sha for name,sha in permission['sourceSha256'].items())
upgrade=json.loads((ROOT/'demo_logs/20261028_153326_035596/upgrade.json').read_text(encoding='utf-8'))
checks['guarded_same_version_reload_ready']=upgrade['phase']=='ready' and upgrade['reloadSameVersion'] is True and upgrade['stopped']==['runtime','executor']
result=dict(passed=all(checks.values()),checks=checks,oldReport=live['stale']['report']['reportId'],freshReport=report['reportId'],
    freshEvidence=live['freshEvidence'],sourceFilesPreserved=len(after['artifactHashes']),missionCount=len(after['missions']),eventCount=len(after['events']))
(FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
files=['autms_runtime/'+name+'.py' for name in ('vertical_preflight','vertical_guard','preflight_context','executor_vertical_preflight','executor','executor_server','flight_adapter','engine','server','idle_upgrade','environment_scene_probe','__init__')]
files+=['tests/'+name+'.py' for name in ('test_vertical_preflight','test_vertical_guard','test_preflight_context','test_vertical_preflight_http','test_idle_upgrade')]+['scripts/demo_launcher.py']
(FOLDER/'implementation_manifest.json').write_text(json.dumps({name:digest(ROOT/name) for name in files},indent=2),encoding='utf-8')
print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v],freshEvidence=live['freshEvidence']['id'])))
if not result['passed']:raise SystemExit(1)
