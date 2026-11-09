"""One fresh attribution/profile preparation. Creates a frozen draft; never starts flight."""
import json
from pathlib import Path
import time
import urllib.request

FOLDER=Path(__file__).resolve().parent
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174/api/runtime/'

def request(route,value=None):
    req=urllib.request.Request(BASE+route,data=None if value is None else json.dumps(value).encode(),headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=25) as response:return json.load(response)

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

health=request('health');ex=request('executor')['executor']
assert health['version']=='0.4.16' and ex['version']=='0.4.16'
assert not health['activeMissionId'] and not health['observationTaskRecoveryPending'] and not health['motionCapturePending']
assert ex['connected'] and ex['phase']=='idle' and ex['telemetry']['landed'] and ex['telemetry']['apiControl'] is False
save('before_profile.json',dict(runtime=health,executor=ex))
accepted=request('collision-attribution',{});save('collision_accepted.json',accepted)
job_id=accepted['jobId'];deadline=time.monotonic()+90
while time.monotonic()<deadline:
    value=request('collision-attribution');assert value['jobId']==job_id
    if not value['active'] or value['quarantined']:break
    time.sleep(.15)
else:raise TimeoutError('Inspect the existing collision job; never resubmit')
save('collision_final.json',value);assert value['state']=='succeeded' and value['restorationVerified']
report=request('collision-attribution/'+job_id+'/report');save('collision_report.json',report)
base=request('base-admissions',dict(collisionId=job_id,artifactSha256=report['artifactSha256']));save('base_reference.json',base)
profile=request('horizontal-admissions',dict(baseProfileId=base['id'],artifactSha256=base['artifactSha256']));save('horizontal_reference.json',profile)
reference=dict(profileId=profile['id'],artifactSha256=profile['artifactSha256'],expectedExecutorInstance=ex['instanceId'])
save('task_profile_reference.json',reference)
task=request('observation-tasks',dict(template='checkpoint_rgbd_return_v1',profileReference=reference,landingPolicy='return_and_land'))
save('task_created.json',task)
print(json.dumps(dict(reference=reference,taskId=task['id'])),flush=True)
