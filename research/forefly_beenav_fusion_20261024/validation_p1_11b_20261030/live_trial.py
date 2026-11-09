"""One fixed flight with one read-only RGBD opportunity; never retry a write."""
import json
from pathlib import Path
import time
import urllib.request

FOLDER=Path(__file__).resolve().parent
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174/api/runtime/'

def request(route,value=None):
    req=urllib.request.Request(BASE+route,data=None if value is None else json.dumps(value).encode(),
        headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=25) as response:return json.load(response)

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

health=request('health');ex=request('executor')['executor']
assert health['version']=='0.4.15' and ex['version']=='0.4.15'
assert ex['phase']=='idle' and ex['connected'] and not ex['quarantined']
assert ex['telemetry']['landed'] and not ex['telemetry']['apiControl']
assert not health['motionCapturePending']
save('before_trial.json',dict(runtime=health,executor=ex))
accepted=request('collision-attribution',{});save('collision_accepted.json',accepted)
job_id=accepted['jobId'];deadline=time.monotonic()+90
while time.monotonic()<deadline:
    job=request('collision-attribution');assert job['jobId']==job_id
    if not job['active'] or job['quarantined']:break
    time.sleep(.15)
else:raise TimeoutError('Read existing attribution job; do not resubmit')
save('collision_final.json',job);assert job['state']=='succeeded' and job['restorationVerified']
collision=request('collision-attribution/'+job_id+'/report');save('collision_report.json',collision)
base=request('base-admissions',dict(collisionId=job_id,artifactSha256=collision['artifactSha256']))
save('base_reference.json',base)
profile=request('horizontal-admissions',dict(baseProfileId=base['id'],artifactSha256=base['artifactSha256']))
save('horizontal_reference.json',profile)
ex=request('executor')['executor']
started=request('horizontal-observation-trials',dict(profileId=profile['id'],artifactSha256=profile['artifactSha256'],
    expectedExecutorInstance=ex['instanceId'],captureBudget=dict(maxFrames=1,maxArtifactBytes=8388608,maxRequestSeconds=.8)))
save('trial_accepted.json',started)
run_id=started['runId'];deadline=time.monotonic()+100;last=None
with (FOLDER/'trial_poll.jsonl').open('x',encoding='utf-8') as stream:
    while time.monotonic()<deadline:
        state=request('horizontal-observation-trials/current');assert state['runId']==run_id
        capture=state.get('observationCapture') or {}
        phase=(state['state'],state.get('horizontalStatus',{}).get('phase'),capture.get('state'))
        if phase!=last:
            stream.write(json.dumps(state,ensure_ascii=False)+'\n');stream.flush();last=phase
            print(json.dumps(dict(runId=run_id,phase=phase,reason=state.get('reason'),usage=capture.get('usage'))),flush=True)
        if (not state['active'] or state['quarantined']) and capture.get('finalized'):break
        time.sleep(.12)
    else:raise TimeoutError('Read existing run and capture ownership; never override or replay')
save('trial_final.json',state)
report=request('horizontal-observation-trials/'+run_id+'/report');save('trial_report.json',report)
save('after_trial.json',dict(runtime=request('health'),executor=request('executor')['executor']))
capture=report['observationCapture']
if state['state']!='passed':raise RuntimeError('Native motion did not pass: '+str(state.get('reason')))
if capture['state']!='captured_unverified':raise RuntimeError('Image not adopted: '+str(capture.get('request',{}).get('error')))
assert capture['usage']['sensorFrameRequests']==1 and capture['usage']['acceptedObservations']==1
