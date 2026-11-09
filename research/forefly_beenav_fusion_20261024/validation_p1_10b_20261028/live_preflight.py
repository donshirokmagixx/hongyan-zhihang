"""Exercise only the new read-only preflight route via the existing BFF."""
import json
import os
from pathlib import Path
import subprocess
import urllib.error
import urllib.request
import uuid

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174'

def request(route,payload=None):
    req=urllib.request.Request(BASE+route,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    try:
        with HTTP.open(req,timeout=18) as reply:return reply.status,json.load(reply)
    except urllib.error.HTTPError as error:return error.code,json.loads(error.read())

health=request('/api/runtime/health')[1]
assert health['version']=='0.4.9' and health['capabilities']['verticalPreflight'] is True
execution=request('/api/runtime/executor')[1]['executor']
assert execution['version']=='0.4.9' and execution['phase']=='idle'
old=dict(id='liftoff-d691f153b8c2445aa4c4180f58cb2f92',
    artifactSha256='c76b2ef06da63d615ba4bbd0652b51a98410f7d2e56fae6affcc9a6435a0e957')
payload=dict(evidenceId=old['id'],artifactSha256=old['artifactSha256'],riseMeters=3.,
    expectedExecutorInstance=execution['instanceId'],commandId='stale-'+uuid.uuid4().hex)
old_status,stale=request('/api/runtime/vertical/preflight',payload)
(FOLDER/'live_attempt.json').write_text(json.dumps(dict(stage='stale',status=old_status,response=stale),ensure_ascii=False,indent=2),encoding='utf-8')
assert old_status==200 and stale['state']=='blocked'
assert stale['liveChecks']['observationFresh'] is False and stale['liveChecks']['evidenceExecutorInstanceMatches'] is False
bad_status,bad=request('/api/runtime/vertical/preflight',dict(payload,telemetry={'landed':True}))
assert bad_status==400
env=dict(os.environ,PYTHONIOENCODING='utf-8')
result=subprocess.run([r'E:/anaconda/envs/airsim_drl/python.exe','-m','autms_runtime.liftoff_probe','--workspace',str(ROOT)],
    cwd=str(ROOT),env=env,capture_output=True,timeout=45)
(FOLDER/'fresh_local_probe.log').write_bytes(result.stdout+result.stderr)
if result.returncode:raise RuntimeError(result.stderr.decode('utf-8',errors='replace'))
fresh=json.loads(result.stdout.decode('utf-8'))
new_payload=dict(payload,evidenceId=fresh['id'],artifactSha256=fresh['artifactSha256'],commandId='fresh-'+uuid.uuid4().hex)
fresh_status,checked=request('/api/runtime/vertical/preflight',new_payload)
(FOLDER/'live_attempt.json').write_text(json.dumps(dict(stage='fresh',status=fresh_status,response=checked),ensure_ascii=False,indent=2),encoding='utf-8')
assert fresh_status==200 and checked['state']=='blocked'
assert all(v for name,v in checked['liveChecks'].items() if name!='sourceEnvelopeReviewed'),checked
assert checked['liveChecks']['sourceEnvelopeReviewed'] is False
for report in (stale,checked):
    assert report['sourceMissingPrerequisites'] and report['commandsSent']==0
    assert all(report[name] is False for name in ('actionGranted','controlLeaseCreated','motionQueued','executionEligible','controlApplied'))
    assert report['reportId'] and report['reportSha256']
record=dict(passed=True,oldEvidence=old,freshEvidence=fresh,stale=dict(status=old_status,report=stale),
    malformed=dict(status=bad_status,response=bad),fresh=dict(status=fresh_status,report=checked),
    controlApplied=False,flightRequests=0,modelRequests=0)
(FOLDER/'live_preflight.json').write_text(json.dumps(record,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(passed=True,oldObservationAge=stale['observationAgeSeconds'],freshObservationAge=checked['observationAgeSeconds'],
    oldReport=stale['reportId'],freshReport=checked['reportId'],freshEvidence=fresh['id'])))
