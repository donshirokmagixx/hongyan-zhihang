"""Read-only acceptance audit; no collision export or sensor acquisition."""
import hashlib
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent
WORKSPACE=FOLDER.parents[2]
sys.path.insert(0,str(WORKSPACE))
from autms_runtime.environment_evidence import latest,evidence_root
from autms_runtime.environment_probe import scene_process
from autms_runtime.regions import load_region,region_digest
from autms_runtime.voxel_geometry import decode_binvox,query_aabb

if __name__=='__main__':
    read=lambda name:json.loads((FOLDER/name).read_text(encoding='utf-8'))
    before,after=read('baseline.json'),read('final.json')
    record=latest(WORKSPACE)['evidence']
    folder=evidence_root(WORKSPACE)/record['id']
    dossier=json.loads((folder/'dossier.json').read_text(encoding='utf-8'))
    probe=dossier['sceneProbe'];deployment=dossier['deployment']
    checks={}
    for key in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes','cameraJobs'):
        checks['unchanged_'+key]=before[key]==after[key]
    checks['global_settings_unchanged']=before['globalSettingsSha256']==after['globalSettingsSha256']
    checks['no_capture_or_camera_lease']=after['leaseCount']==0 and after['services']['runtime']['activeCameraJobId'] is None
    checks['versions_047']=all(after['services'][key]['version']=='0.4.7' for key in ('runtime','executor'))
    checks['maintenance_cleared']=after['services']['runtime']['maintenance'] is False
    telemetry=after['services']['executor']['telemetry']
    checks['idle_ground_api_released']=telemetry['landed'] is True and telemetry['apiControl'] is False and telemetry['speed']==0
    checks['models_not_loaded']=all(v['loaded'] is False for v in after['services']['perception']['models'].values())
    checks['same_rpc_process_generation']=scene_process(WORKSPACE)==dossier['sceneProcessIdentity']
    checks['live_reader_identity']=record['currentProcessAssociation']=='same_process_generation'
    checks['inventory_complete']=deployment['complete'] and not deployment['issues'] and len(deployment['files'])==7066
    checks['inventory_byte_accounting']=sum(v['bytes'] for v in deployment['files'])==deployment['totalBytesHashed']==6403773658
    checks['paired_frame_registration']=probe['registration']['state']=='verified' and probe['registration']['actorName']=='SimpleFlight'
    checks['sensor_time_order']=int(probe['bodyAfter']['sensorTimestampNs'])>int(probe['bodyBefore']['sensorTimestampNs'])
    checks['bound_original_artifacts']=all(hashlib.sha256((folder/v['file']).read_bytes()).hexdigest()==v['sha256'] for v in dossier['artifacts'])
    grid=decode_binvox((folder/'collision.binvox').read_bytes(),probe['request'])
    checks['grid_73728_cells']=len(grid['cellValues'])==73728 and grid['occupiedCellCount']==4977
    outcomes=[]
    for candidate in probe['candidates']:
        bounds=dict(id=candidate['candidateId'],**candidate['boundsVehicleLocalNed'])
        result=query_aabb(grid,bounds)
        outcomes.append(result)
        checks['recomputed_'+candidate['candidateId']]=all(result[k]==candidate[k] for k in
            ('status','coverageComplete','intersectingCellCount','occupiedIntersectionCount'))
    checks['five_sampled_free_one_blocked']=sum(v['status']=='free_sampled' for v in outcomes)==5 and sum(v['status']=='blocked' for v in outcomes)==1
    checks['blocked_transition_not_obstacle_attribution']=next(v for v in outcomes if v['candidateId']=='takeoff-transition')['occupiedIntersectionCount']==336
    region=load_region(WORKSPACE,'city_spawn_low_candidate_v1')
    checks['region_not_promoted']=region_digest(region)==dossier['regionDigest'] and region['freeVolumes']==[] and region['review']['state']=='pending'
    checks['no_clearance_or_mission_evidence']=(dossier['executionEligible'] is False and dossier['acceptedAsCompletionEvidence'] is False and
        all(v['executionEligible'] is False for v in outcomes))
    checks['no_images_or_models_in_probe']=dossier['usage']['imagesRequested']==0 and dossier['usage']['modelRequests']==0
    checks['browser_acceptance']=read('browser_acceptance.json')['passed']
    offsets={axis:probe['registration']['globalBodyPose']['pose'][axis]-probe['registration']['vehicleBodyPose']['pose'][axis] for axis in ('x','y','z')}
    result=dict(passed=all(checks.values()),checks=checks,evidenceId=record['id'],artifactSha256=record['artifactSha256'],
        inventoryDigest=deployment['inventoryDigest'],usage=dossier['usage'],globalMinusVehicleNed=offsets,
        collisionResults=outcomes,scope='new independent environment record; all historical mission data unchanged')
    (FOLDER/'preservation_and_live_audit.json').write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8')
    print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v],offsets=offsets)))
    if not result['passed']: raise SystemExit(1)
