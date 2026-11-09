"""Run one grounded reversible collision transaction through the existing BFF."""
import json
from pathlib import Path
import time
import urllib.request
import urllib.error
FOLDER=Path(__file__).resolve().parent
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174/api/runtime/'

def request(route,payload=None):
    req=urllib.request.Request(BASE+route,data=None if payload is None else json.dumps(payload).encode(),headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=15) as reply:return reply.status,json.load(reply)

status,health=request('health')
assert health['version']=='0.4.10'
# Start exactly once; a transport error must be resolved by reading status,
# never by automatically resubmitting a possibly accepted state mutation.
_,started=request('collision-attribution',{})
(FOLDER/'accepted.json').write_text(json.dumps(started,ensure_ascii=False,indent=2),encoding='utf-8')
job_id=started['jobId'];deadline=time.monotonic()+90
last=None
with (FOLDER/'poll.jsonl').open('a',encoding='utf-8') as stream:
    while time.monotonic()<deadline:
        _,job=request('collision-attribution')
        if job['jobId']!=job_id:raise ValueError('Collision job identity changed')
        if job['state']!=last:
            stream.write(json.dumps(job,ensure_ascii=False)+'\n');stream.flush();last=job['state']
        if not job['active'] or job['quarantined']:break
        time.sleep(.15)
    else:raise TimeoutError('Read existing collision status before any further action')
(FOLDER/'final_job.json').write_text(json.dumps(job,ensure_ascii=False,indent=2),encoding='utf-8')
if job['state']!='succeeded' or job['restorationVerified'] is not True:
    raise RuntimeError('Collision transaction did not succeed: '+str(job.get('reason')))
_,report=request('collision-attribution/'+job_id+'/report')
(FOLDER/'live_result.json').write_text(json.dumps(report,ensure_ascii=False,indent=2),encoding='utf-8')
analysis=report['evidence']['analysis']
print(json.dumps(dict(jobId=job_id,restorationVerified=True,simulationStateWrites=job['simulationStateWrites'],
    voxelRequests=job['voxelRequests'],reviewCandidate=analysis['simulationScopedReviewReady'],
    retained=analysis['occupiedCellsRetained'],selfDifference=analysis['selfOnlyDifference']['count'],
    outside=analysis['outsideBodyDifference']['count'],blockingReasons=analysis['blockingReasons'])))
