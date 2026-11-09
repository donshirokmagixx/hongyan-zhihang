"""Independent offline reconstruction and read-only preservation audit."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent
ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime import vehicle_envelope_probe as probe
from autms_runtime.vehicle_components import (discover_actor,component_queries,parse_component_snapshot,
    envelope_bindings,parse_camera_glyph)
from autms_runtime.vehicle_envelope import build_vehicle_envelope
from autms_runtime.environment_evidence import latest as latest_environment
from autms_runtime.contact_evidence import latest as latest_contact
from autms_runtime.regions import load_region,region_digest

def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

def same_numeric(left,right):
    # Python 3.8/3.11 math.hypot can differ by one ULP. Identity and source
    # hashes remain exact; only reconstructed finite geometry gets 1e-12 tolerance.
    if isinstance(left,float) and isinstance(right,float):
        return math.isfinite(left) and math.isfinite(right) and math.isclose(left,right,rel_tol=1e-12,abs_tol=1e-12)
    if isinstance(left,dict) and isinstance(right,dict):
        return left.keys()==right.keys() and all(same_numeric(left[k],right[k]) for k in left)
    if isinstance(left,list) and isinstance(right,list):
        return len(left)==len(right) and all(same_numeric(a,b) for a,b in zip(left,right))
    return type(left)==type(right) and left==right

spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
baseline=json.loads((FOLDER/'baseline.json').read_text(encoding='utf-8'))
final=snap.snapshot()
(FOLDER/'final.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),encoding='utf-8')
record=json.loads((probe.evidence_root(ROOT)/'latest.json').read_text(encoding='utf-8'))
folder=probe.evidence_root(ROOT)/record['id']
raw=(folder/'dossier.json').read_bytes();dossier=json.loads(raw)
load=lambda name:json.loads((folder/name).read_text(encoding='utf-8'))
queries=load('queries.json');assets=load('assets.json');envelope=load('envelope.json')
snapshot=parse_component_snapshot(dossier['actorPath'],''.join(q['log'] for q in queries['queries']))
children=load('child_inventory.json');candidate=load('candidate_profile.json')
checks={}
for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
    checks['unchanged_'+key]=baseline[key]==final[key]
checks['global_settings_unchanged']=baseline['globalSettingsSha256']==final['globalSettingsSha256']
checks['scene_not_restarted_during_stage']=baseline['scene']==final['scene']
checks['service_instances_preserved']=all(baseline['services'][name]['instanceId']==final['services'][name]['instanceId'] for name in ('runtime','executor'))
checks['perception_preserved']=baseline['services']['perception']['pid']==final['services']['perception']['pid']
checks['models_unloaded']=all(v['loaded'] is False for v in final['services']['perception']['models'].values())
checks['dossier_sha_bound']=hashlib.sha256(raw).hexdigest()==record['artifactSha256']
checks['artifact_hashes_bound']=all(digest(folder/v['file'])==v['sha256'] and (folder/v['file']).stat().st_size==v['bytes'] for v in dossier['artifacts'])
checks['asset_inputs_stable']=all(digest(ROOT/v['relativePath'])==v['sha256'] for v in assets['sourceFiles'])
checks['scene_process_generation_bound']=probe.scene_process(ROOT)==dossier['sceneProcessIdentity']
checks['discovery_exact']=discover_actor(queries['discovery']['log'])==dossier['actorPath']
checks['fixed_property_allowlist']=[q['command'] for q in queries['queries']]==component_queries(dossier['actorPath'])
checks['all_118_properties']=snapshot['assignmentCount']==118 and snapshot['bindingEligible'] is True and not snapshot['missingFields'] and not snapshot['unsupportedReasons']
checks['snapshot_recomputed']=snapshot==load('components.json')
checks['envelope_recomputed']=same_numeric(build_vehicle_envelope(assets,envelope_bindings(snapshot)),envelope)
checks['continuous_rotor_sweeps']=all(c['collisionHullSweep']['rotationCoverage']=='continuous_360_degrees' for c in envelope['components'] if c['kind']=='rotor')
checks['separate_attitude_bound']=envelope['physicalBoundsReference']['fullAttitudeSphereRadiusMeters']>envelope['physicalBoundsReference']['fullYawRadiusMetersUpperBound']>.5
checks['old_radius_conflict_retained']=all(envelope['legacyRadiusComparison'][k] for k in ('collisionHullConflict','physicalReferenceConflict'))
checks['candidate_075_pending']=candidate['bodyRadiusMeters']==.75 and candidate['reviewState']=='pending' and not candidate['localisationMarginIncluded'] and not candidate['safetyMarginIncluded']
checks['ten_child_enumerations']=len(children['entries'])==10 and children['consoleRequests']==30
checks['five_disabled_debug_glyphs']=children['state']=='disabled_debug_glyphs_only' and candidate['childCameraPrimitiveInventoryState']==children['state']
glyphs=[]
for entry in children['entries']:
    if entry['className']=='PrimitiveComponent':
        path=snapshot['childActorReferences'][entry['camera']]['objectPath']
        rebuilt=parse_camera_glyph(path,''.join(v['log'] for v in entry['glyphQueries']))
        glyphs.append(rebuilt==entry['glyphReview'] and rebuilt['excludedFromActiveSimulationEnvelope'] is True)
    else:glyphs.append(entry['count']==0)
checks['glyph_reviews_recomputed']=len(glyphs)==10 and all(glyphs)
checks['49_readonly_console_requests']=dossier['usage']==dict(consoleRequests=49,imageRequests=0,modelRequests=0,flightRequests=0)
checks['no_completion_or_control_granted']=all(dossier[v] is False for v in ('executionEligible','acceptedAsCompletionEvidence','controlApplied','physxShapesVerified','loadedAssetBytesVerified'))
rt=final['services']['runtime'];ex=final['services']['executor'];tel=ex['telemetry']
checks['versions_unchanged_048']=rt['version']==ex['version']=='0.4.8'
checks['grounded_idle_released']=ex['phase']=='idle' and tel['landed'] is True and tel['apiControl'] is False and tel['speed']==0
checks['no_ownership_or_maintenance']=final['leaseCount']==0 and not rt['maintenance'] and rt['activeMissionId'] is None and rt['activeCameraJobId'] is None and ex['diagnosticId'] is None and not rt['captureRecoveryPending'] and not rt['surveyPending']
checks['frozen_environment_preserved']=latest_environment(ROOT)['evidence']['artifactSha256']=='2d8863c383e8c57e86d3c7ea61534c1bccea42ff9a86c425c9920a2cd9d0ec26'
contact=latest_contact(ROOT)['evidence']
checks['frozen_contact_preserved']=contact['artifactSha256']=='ff0183917ade226dc2f272c1b891022e461a6c8edf3546ac62018e5dc99c984e'
checks['old_snapshots_not_rebound']=contact['currentProcessAssociation']=='historical_or_unknown'
old=json.loads((ROOT/'research/mainline_20261020/assets/contact_evidence'/contact['id']/'dossier.json').read_text(encoding='utf-8'))
checks['old_region_not_promoted']=region_digest(load_region(ROOT,'city_spawn_low_candidate_v1'))==old['regionDigest']
result=dict(passed=all(checks.values()),checks=checks,recordId=record['id'],artifactSha256=record['artifactSha256'],
    sourceFilesPreserved=len(final['artifactHashes']),missionCount=len(final['missions']),eventCount=len(final['events']),
    physicalBounds=envelope['physicalBoundsReference'],candidate=candidate)
(FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
files=['autms_runtime/vehicle_components.py','autms_runtime/vehicle_envelope.py','autms_runtime/vehicle_envelope_probe.py',
    'tests/test_vehicle_components.py','tests/test_vehicle_envelope.py','tests/test_vehicle_envelope_probe.py','scripts/demo_launcher.py']
(FOLDER/'implementation_manifest.json').write_text(json.dumps({name:digest(ROOT/name) for name in files},indent=2),encoding='utf-8')
print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v],recordId=record['id'])))
if not result['passed']:raise SystemExit(1)
