"""Write the closeout receipt and update resume pointers; no business mutations."""
from datetime import datetime,timezone
import hashlib
import json
from pathlib import Path
import re
import socket
import urllib.parse
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
DATA=ROOT/'research/mainline_20261020/runtime_data'
TASK='observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf'
RUN='vertical-ed66cab6882046958ca15cad6ab45c7a'

def read(name):return json.loads((FOLDER/name).read_text(encoding='utf-8'))
def write(path,value):path.write_text(json.dumps(value,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
def digest(path):return hashlib.sha256(path.read_bytes()).hexdigest()

required=['reconciliation_checks.json','preservation_report.json','browser_acceptance.json','frontend_checks.json']
assert all(read(name)['passed'] is True for name in required)
initial=read('targeted_checks.json');repeat=read('targeted_checks_recheck.json')
assert next(c for c in initial['checks'] if c['environment']=='python311')['passed'] is True
assert repeat['passed'] is True and repeat['checks'][0]['testsRun']==127
assert initial['sourceSha256']==repeat['sourceSha256']
assert all(digest(ROOT/p)==sha for p,sha in repeat['sourceSha256'].items())
assert repeat['originalPermissionCaseSourceStillMatches'] is True

task=json.loads((DATA/'observation_tasks'/(TASK+'.json')).read_text(encoding='utf-8'))
assert task['state']=='reconciled' and task['runId']==RUN
assert not (DATA/'observation_task_dispatch_unresolved.json').exists()
http=urllib.request.build_opener(urllib.request.ProxyHandler({}))
with http.open('http://127.0.0.1:5174/api/runtime/health',timeout=5) as response:health=json.load(response)
assert health['service']=='autms-research-runtime' and health['version']=='0.4.16'
assert Path(health['workspace']).resolve()==ROOT and not health['observationTaskRecoveryPending']
assert health['activeMissionId'] is None and not health['captureRecoveryPending'] and not health['motionCapturePending']
ports={}
for port in (5174,5180,5181,5182,41451):
    with socket.socket() as sock:
        sock.settimeout(.3);ports[str(port)]=sock.connect_ex(('127.0.0.1',port))==0
assert ports=={'5174':True,'5180':True,'5181':False,'5182':False,'41451':False}
write(FOLDER/'final_health.json',dict(health=health,listeningPorts=ports,scope='record_viewing_only'))

docs=list((ROOT/'docs/memory').glob('*.md'))+list((ROOT/'docs/memory/LOGS').glob('*.md'))
docs += [ROOT/'AGENTS.md',FOLDER.parent/'P1.12_统一有限观察任务与三页验收_20261106.md']
links=[];missing=[]
for doc in docs:
    for target in re.findall(r'\[[^\]]*\]\(([^)]+)\)',doc.read_text(encoding='utf-8')):
        target=target.strip('<>')
        if re.match(r'^(?:https?://|mailto:|#|plugin:|app:)',target):continue
        target=urllib.parse.unquote(target.split('#',1)[0])
        path=Path(target) if Path(target).is_absolute() else doc.parent/target
        item=dict(document=doc.relative_to(ROOT).as_posix(),target=target,exists=path.exists())
        links.append(item)
        if not item['exists']:missing.append(item)
write(FOLDER/'memory_links.json',dict(passed=not missing,checked=len(links),missing=missing,scope='memory pages/logs, root protocol and new acceptance document; file targets only'))
assert not missing,missing

old_path=FOLDER.parent/'validation_p1_12_20261031/progress.json'
old=json.loads(old_path.read_text(encoding='utf-8'))
old.setdefault('previousResume_20261031',old['resume'])
old.update(state='complete_p112_closeout',completedDateAsiaShanghai='2026-11-06',
           closeoutEvidenceDirectory=FOLDER.relative_to(ROOT).as_posix(),
           currentDeployment=dict(runtimeVersion='0.4.16',mode='record_viewing_only',executorRunning=False,sceneRunning=False,perceptionRunning=False))
old['verification'].update(fullRegression='Historical 923 ordinary / 450 native checks from 2026-10-31; subsequent hotfix separately tested',
    liveTask='2026-10-31 motion passed and RGBD captured; 2026-11-06 explicitly reconciled without replay',
    closeout='25 reconciliation, 33 preservation and 42 browser checks passed',
    currentTargeted='127 relevant checks passed in each interpreter; first native loopback failure retained, same-source recheck passed',
    currentFrontend='build and test:p0 passed on 2026-11-06')
old['historicalLiveMonitor_20261031']=old.get('liveMonitor')
old['liveMonitor']='Finished; do not resume or reuse the old process identity'
old['resume']=['P1.12 closeout is complete; read docs/memory/NEXT_STEPS.md for the current mainline.',
    'This task is reconciled: never resend its start or reuse its expired admission.',
    'For new simulation work, use the desktop research launcher and verify fresh workspace/service/scene identities.',
    'Follow the 2026-11-06 confirmed execution-verification/local-recovery direction; model/action/difficult-case choices remain subject to the pending interview.']
write(old_path,old)

receipt=dict(dateAsiaShanghai='2026-11-06',stage='P1.12',state='complete',passed=True,sourceVersion='0.4.16',
    newFlightToday=False,newCaptureToday=False,onlineModelCallsToday=False,productionSourceChangedToday=False,
    taskId=TASK,runId=RUN,taskState=task['state'],
    results=read('after_report.json')['result'],
    engineeringChecks=dict(reconciliation=25,preservation=33,browser=42),
    targetedChecks=dict(python311=127,native38=127,nativeInitialFailureRetained=True),
    deployment=dict(mode='record_viewing_only',listeningPorts=ports),
    report='research/forefly_beenav_fusion_20261024/P1.12_统一有限观察任务与三页验收_20261106.md',
    nextSteps='docs/memory/NEXT_STEPS.md')
write(FOLDER/'closeout.json',receipt)
write(FOLDER/'progress.json',receipt)
files=[p for p in FOLDER.iterdir() if p.is_file() and p.name not in ('artifact_manifest.json','runtime.stdout.log','runtime.stderr.log','web.stdout.log','web.stderr.log')]
files += list((ROOT/'output/playwright/p1_12_20261106').glob('*.png'))
files += docs+[old_path,ROOT/'research/mainline_20261020/实施进度.md']
manifest={p.relative_to(ROOT).as_posix():dict(bytes=p.stat().st_size,sha256=digest(p)) for p in sorted(set(files))}
write(FOLDER/'artifact_manifest.json',dict(scope='Fixed closeout evidence, screenshots and updated memory at this timestamp; active service logs excluded',files=manifest))
print(json.dumps(dict(passed=True,stage='P1.12',taskState=task['state'],linkTargetsChecked=len(links),evidenceFiles=len(manifest))))
