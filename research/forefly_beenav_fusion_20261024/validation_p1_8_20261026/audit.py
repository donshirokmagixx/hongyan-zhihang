"""Recompute frozen P1.8 diagnostics. No new RPC query or model/flight action."""
import hashlib
import importlib.util
import json
import math
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent
WORKSPACE=FOLDER.parents[2]
sys.path.insert(0,str(WORKSPACE))
from autms_runtime.contact_evidence import latest,evidence_root,parent_dossier
from autms_runtime.contact_geometry import analyze_contact
from autms_runtime.environment_evidence import latest as latest_environment
from autms_runtime.regions import load_region,region_digest
from autms_runtime.voxel_geometry import decode_binvox,query_aabb

if __name__=='__main__':
    spec=importlib.util.spec_from_file_location('snapshot',FOLDER.parent/'validation_p1_6_20261026/snapshot.py')
    snap=importlib.util.module_from_spec(spec);spec.loader.exec_module(snap)
    final=snap.snapshot()
    (FOLDER/'final.json').write_text(json.dumps(final,ensure_ascii=False,indent=2),encoding='utf-8')
    before=json.loads((FOLDER/'baseline.json').read_text(encoding='utf-8'))
    record=latest(WORKSPACE)['evidence'];folder=evidence_root(WORKSPACE)/record['id']
    raw=(folder/'dossier.json').read_bytes();d=json.loads(raw)
    parent_folder,parent=parent_dossier(WORKSPACE,d['sourceEnvironment'])
    checks={}
    for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
        checks['unchanged_'+key]=before[key]==final[key]
    checks['global_settings_unchanged']=before['globalSettingsSha256']==final['globalSettingsSha256']
    checks['scene_identity_unchanged']=before['scene']==final['scene']
    checks['perception_process_unchanged']=before['services']['perception']['pid']==final['services']['perception']['pid']
    checks['models_remain_unloaded']=all(v['loaded'] is False for v in final['services']['perception']['models'].values())
    runtime,executor=final['services']['runtime'],final['services']['executor']
    checks['versions_048']=runtime['version']==executor['version']=='0.4.8'
    checks['maintenance_clear']=runtime['maintenance'] is False
    checks['all_ownership_clear']=(final['leaseCount']==0 and runtime['activeMissionId'] is None and
        runtime['activeCameraJobId'] is None and executor['activeCameraJobId'] is None and executor['diagnosticId'] is None and
        not runtime['captureRecoveryPending'] and not runtime['surveyPending'])
    telemetry=executor['telemetry']
    checks['idle_ground_api_released']=telemetry['landed'] is True and telemetry['apiControl'] is False and telemetry['speed']==0
    checks['same_scene_process_record']=record['currentProcessAssociation']=='same_process_generation'
    checks['parent_index_preserved']=latest_environment(WORKSPACE)['evidence']['artifactSha256']==d['sourceEnvironment']['artifactSha256']
    checks['dossier_hash_bound']=hashlib.sha256(raw).hexdigest()==record['artifactSha256']
    checks['all_original_files_bound']=all(hashlib.sha256((folder/v['file']).read_bytes()).hexdigest()==v['sha256'] for v in d['artifacts'])
    fine=decode_binvox((folder/'collision.binvox').read_bytes(),d['probe']['request'])
    coarse=decode_binvox((parent_folder/'collision.binvox').read_bytes(),parent['sceneProbe']['request'])
    checks['fixed_refinement']=d['probe']['request']['collectionProfile']=='ground_contact_v1' and len(fine['cellValues'])==110592 and fine['request']['resolutionMeters']==.125
    checks['all_occupied_retained']=fine['occupiedCellCount']==9302==d['analysis']['occupiedCellsRetained']
    region=parent['regionSnapshot'];target=region['observationCandidates'][0]['position']
    analysis=analyze_contact(fine,d['probe']['bodyAfter']['pose'],region['envelope'],target)
    checks['independent_recompute']=analysis==d['analysis']
    checks['continuous_contact_still_blocked']=analysis['contact']['result']['status']=='blocked' and analysis['contact']['result']['occupiedIntersectionCount']==2152
    checks['omitted_initial_phase_retained']=(analysis['handoverSuggestion']['contactPhaseGap']['unresolved'] is True and
        analysis['handoverSuggestion']['contactPhaseGap']['result']['status']=='blocked' and
        analysis['handoverSuggestion']['completeTakeoffPathVerified'] is False)
    support=analysis['supportCandidate']
    checks['604_annular_columns']=support['state']=='candidate' and support['supportedColumns']==support['coveredColumns']==support['expectedColumns']==604
    checks['refined_surface_interval']=support['terrainSurfaceIntervalNed']==dict(min=1.75,max=1.875)
    old=d['coarseComparison']['supportCandidate']['terrainSurfaceIntervalNed']
    checks['interval_width_halved']=support['terrainSurfaceIntervalNed']['max']-support['terrainSurfaceIntervalNed']['min']==(old['max']-old['min'])/2
    checks['actor_scale_recorded']=d['observedActorScale']==dict(x=1.,y=1.,z=1.)
    assets=d['vehicleAssets'];body=assets['assetLocal']['body']['collision']
    vertices=[p for c in body['convexElements'] for p in c['vertexData']['value']]
    box=dict(min=[min(p[i] for p in vertices) for i in range(3)],max=[max(p[i] for p in vertices) for i in range(3)])
    checks['32_vertices_match_box']=len(vertices)==32 and box==body['aabbCm'] and box==body['convexElements'][0]['elemBox']['value']
    radius=max(math.hypot(p[0],p[1]) for p in vertices)/100
    checks['local_radius_exceeds_old_hypothesis']=math.isclose(radius,.613894877489921,abs_tol=1e-12) and radius>region['envelope']['bodyRadiusMeters']
    checks['six_assets_match_parent']=d['vehicleAssetBinding']['state']=='parent_inventory_match' and len(assets['sourceFiles'])==6
    checks['blueprint_binding_recorded']=assets['blueprint']['constructionGraph']['bodyMeshIsSerializedConstructionRoot'] is True
    handover=record['summary']['handoverSuggestion']
    checks['undersized_hypothesis_not_adopted']=handover['state']=='unknown' and all(handover[k] is None for k in ('pose','minimumTestedRiseMeters','result','contactPhaseGap'))
    checks['numeric_counterfactual_kept']=analysis['handoverSuggestion']['minimumTestedRiseMeters']==1.5 and len(analysis['airborneCandidates'])==13
    scenario=d['assetReferenceScenario']
    checks['asset_reference_not_certified']=scenario['bodyRadiusMeters']==.65 and scenario['componentTransformsVerified'] is False and scenario['executionEligible'] is False
    contact=json.loads((folder/'last_contact.json').read_text(encoding='utf-8'))
    checks['last_contact_remains_historical']=contact['state']=='historical_event' and contact['currentContactVerified'] is False and contact['ageIntervalSeconds'][0]>0
    checks['historical_contact_geometrically_consistent']=support['terrainSurfaceIntervalNed']['min']<=contact['impactPoint']['z']<=support['terrainSurfaceIntervalNed']['max'] and contact['normal']['z']<-.99
    current_region=load_region(WORKSPACE,'city_spawn_low_candidate_v1')
    checks['region_not_promoted']=region_digest(current_region)==d['regionDigest'] and not current_region['freeVolumes'] and current_region['review']['state']=='pending'
    checks['no_clearance_or_completion']=d['executionEligible'] is False and d['acceptedAsCompletionEvidence'] is False and d['controlApplied'] is False
    checks['parent_inventory_reused']=d['assetInventoryRehashed'] is False
    browser=json.loads((FOLDER/'browser_acceptance.json').read_text(encoding='utf-8'))
    checks['browser_passed']=browser['passed'] and not browser['consoleErrors'] and not browser['posts']
    result=dict(passed=all(checks.values()),checks=checks,recordId=record['id'],artifactSha256=record['artifactSha256'],
        fineCells=len(fine['cellValues']),coarseCells=len(coarse['cellValues']),surfaceInterval=support['terrainSurfaceIntervalNed'],
        assetLocalRadiusXYMeters=radius,lastContactScope='historical_event_only',
        sourceFilesPreserved=len(final['artifactHashes']),missionCount=len(final['missions']),eventCount=len(final['events']))
    (FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v])))
    if not result['passed']:raise SystemExit(1)
