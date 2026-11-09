"""Verify the persisted real ground-camera run and unchanged historical sources."""
import hashlib
import json
from pathlib import Path
import sys
import urllib.request

FOLDER=Path(__file__).resolve().parent
WORKSPACE=FOLDER.parents[2]
sys.path.insert(0,str(WORKSPACE))
from autms_runtime.camera_geometry import compare_poses,orientation_for_world_angles,relative_to_world
from autms_runtime.process_identity import generation_alive

HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
MID='mission-91d2d68719514b4aa61dc97c617c36db'
FIRST='mission-ca47cfcb785d4e6a9308a73bf3866a40'
SID='survey-3d74feb1519f4f618ba6889d0381e726'
def read(name): return json.loads((FOLDER/name).read_text(encoding='utf-8'))
def get(route):
    with HTTP.open('http://127.0.0.1:5180/api/runtime/'+route,timeout=5) as response: return json.load(response)
def save(name,value): (FOLDER/name).write_text(json.dumps(value,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':
    baseline,ready,final=read('baseline.json'),read('services_ready.json'),read('final.json')
    report=get('missions/'+MID+'/report')
    events=get('missions/'+MID+'/events')['events']
    first=get('missions/'+FIRST+'/report')
    survey=get('missions/'+MID+'/surveys/'+SID)
    job=report['cameraJob'];mission=report['mission']
    observations=[e['payload'] for e in events if e['eventType']=='observation_captured']
    checks={}
    def check(name,value): checks[name]=bool(value)
    for table in ('missions','events','execution_diagnostics','geometry_surveys','artifactHashes'):
        check('historical_'+table,all(final[table].get(k)==v for k,v in baseline[table].items()))
    check('global_settings_preserved',baseline['globalSettingsSha256']==final['globalSettingsSha256'])
    check('scene_identity_preserved_after_start',ready['scene']==final['scene'])
    check('perception_process_preserved',ready['services']['perception']['pid']==final['services']['perception']['pid'])
    check('versions_046',all(final['services'][name]['version']=='0.4.6' for name in ('runtime','executor')))
    health,execution=final['services']['runtime'],final['services']['executor']
    check('all_control_slots_clear',final['leaseCount']==0 and health['activeMissionId'] is None and
        health['activeCameraJobId'] is None and execution['activeCameraJobId'] is None and
        execution['diagnosticId'] is None and not health['captureRecoveryPending'] and not health['surveyPending'])
    check('idle_ground_api_released',execution['connected'] and execution['telemetry']['landed'] is True and
        execution['telemetry']['apiControl'] is False and execution['telemetry']['speed']==0)
    check('no_loaded_models',all(m['loaded'] is False for m in final['services']['perception']['models'].values()))
    camera_check=compare_poses(read('before_camera.json')['cameraPose'],read('after_camera.json')['cameraPose'],.001,.01)
    body_check=compare_poses(read('before_camera.json')['bodyPose'],read('after_camera.json')['bodyPose'],.001,.01)
    check('original_camera_restored',camera_check['matches'] and job['restoreVerified'] is True and job['state']=='completed')
    check('body_unchanged',body_check['matches'])
    check('three_requests_and_acceptances',mission['observationCount']==3 and mission['usage']['sensorFrameRequests']==3 and
        mission['usage']['acceptedObservations']==3 and mission['usage']['discardedObservations']==0)
    check('single_worker_confirmed_exit',mission['captureSession']['processStarts']==1 and
        mission['captureSession']['requests']==3 and mission['captureSession']['replies']==3 and
        mission['captureSession']['exitConfirmed'] is True and mission['captureSession']['queueOverflows']==0 and
        not generation_alive(mission['captureLifecycle']['processIdentity']))
    check('no_model_requests',all(mission['usage'][k]==0 for k in ('llmRequests','dinoRequests','featureEncodeRequests','perceptionRequests')))
    check('task_unknown',mission['state']=='unconfirmed' and all(v=='unknown' for v in mission['result'].values()))
    check('four_camera_writes_no_flight',job['cameraWrites']==4 and job['recoveryAttempts']==0 and job['flightControlApplied'] is False)
    check('registered_mount_frame',job['mountProfile']=='city_builtin_front_center_child_v1' and
        abs(job['originalCommand']['pose']['x'])<.005 and abs(job['originalRelative']['pose']['x']-.46)<.005)
    check('three_distinct_receipts',[p['cameraActionReceipt']['viewIndex'] for p in observations]==[0,1,2])
    pose_checks=[]
    for index,packet in enumerate(observations):
        view=job['plan'][index]
        desired=relative_to_world(job['bodyOrigin'],orientation_for_world_angles(job['bodyOrigin'],
            view['yawDegrees'],view['pitchDegrees'],job['originalRelative']['pose']))
        pose_checks.append(compare_poses(desired,packet,.03,1))
        receipt=packet['cameraActionReceipt']
        check('view_'+str(index)+'_body_and_rgbd',receipt['rgbPoseCheck']['matches'] and receipt['depthPoseCheck']['matches'] and
            receipt['groundedBeforeAndAfter'] and all(c['poseCheck']['matches'] and c['speedMetersPerSecond']<=.05
            for c in receipt['bodyEnvelopeChecks'].values()))
    check('all_world_targets_verified',all(p['matches'] for p in pose_checks))
    seq=lambda kind: [e['seq'] for e in events if e['eventType']==kind]
    check('receipt_and_cleanup_order',len(seq('camera_point_verified'))==3 and
        all(a<b<c for a,b,c in zip(seq('camera_point_verified'),seq('capture_requested'),seq('observation_captured'))) and
        seq('observation_captured')[-1]<seq('capture_worker_stopped')[0]<seq('camera_restore_requested')[0]<
        seq('camera_job_finished')[0]<seq('resource_usage_reconciled')[0])
    added={k:v for k,v in final['artifactHashes'].items() if k not in baseline['artifactHashes']}
    artifact_bytes=sum((WORKSPACE/'research/mainline_20261020/runtime_data'/k).stat().st_size for k in added)
    check('artifact_bytes_exact',len(added)==9 and artifact_bytes==mission['usage']['artifactBytes']==mission['usageRecovery']['observedArtifactBytes'])
    check('cost_reconciled_once',len(seq('resource_usage_reconciled'))==1 and mission['usageRecovery']['state']=='reconciled' and
        mission['usageRecovery']['evidenceAdopted'] is False)
    check('failure_record_preserved_and_restored',first['mission']['state']=='failed' and first['mission']['usage']['sensorFrameRequests']==0 and
        first['cameraJob']['cameraWrites']==3 and first['cameraJob']['restoreVerified'] is True and
        first['mission']['usageRecovery']['state']=='reconciled')
    summary=survey['survey']['summary']
    check('new_survey_three_views_no_clearance',summary['uniqueViewCount']==3 and summary['cameraBaselineMeters']==0 and
        summary['unknownCount']==6 and summary['supportedCount']==0 and survey['survey']['executionEligible'] is False and
        survey['survey']['acceptedAsCompletionEvidence'] is False)
    check('browser_acceptance',read('browser_acceptance.json')['passed'])
    save('live_report.json',report);save('live_events.json',dict(events=events));save('live_survey.json',survey)
    save('final_first_attempt_report.json',first)
    result=dict(passed=all(checks.values()),checks=checks,cameraRestoration=camera_check,bodyPreservation=body_check,
        targetPoseChecks=pose_checks,missionId=MID,runId=mission['runId'],surveyId=SID,
        usage=mission['usage'],surveyUsage=survey['survey']['usage'],
        counts=dict(missions=len(final['missions']),events=len(final['events']),diagnostics=len(final['execution_diagnostics']),
            surveys=len(final['geometry_surveys']),artifacts=len(final['artifactHashes']),leases=final['leaseCount']))
    save('preservation_and_live_audit.json',result)
    print(json.dumps(dict(passed=result['passed'],checks=len(checks),failed=[k for k,v in checks.items() if not v],
                         counts=result['counts'],artifactBytes=artifact_bytes)))
    if not result['passed']: raise SystemExit(1)
