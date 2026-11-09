"""One fixed trial only. Persist accepted identities; never retry writes."""
import importlib.util
import json
from pathlib import Path
import subprocess
import time
import urllib.request
from datetime import datetime,timezone

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[3]
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174/api/runtime/'

def request(route,value=None):
    req=urllib.request.Request(BASE+route,data=None if value is None else json.dumps(value).encode(),
        headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=25) as reply:return json.load(reply)

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

def capture(state):
    record=dict(runId=state['runId'],phase=state['state'],stage=state.get('horizontalStatus'),
        recordedAt=datetime.now(timezone.utc).isoformat(),acceptedAsCompletionEvidence=False)
    try:
        spec=importlib.util.spec_from_file_location('display',ROOT/'scripts/present_airsim_window.py')
        display=importlib.util.module_from_spec(spec);spec.loader.exec_module(display)
        window=display.inspect_window(ROOT,False);record['window']=window
        if not window['foregroundIsScene']:
            record.update(captured=False,reason='scene_window_not_foreground');return
        command='''Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class TrialDpi { [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context); }'
[TrialDpi]::SetThreadDpiAwarenessContext([IntPtr](-4)) | Out-Null
& 'C:/Users/35128/.codex/skills/screenshot/scripts/take_screenshot.ps1' -Mode temp -WindowHandle '''+str(window['windowHandle'])
        result=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-Command',command],
            capture_output=True,text=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        path=Path(result.stdout.strip().splitlines()[-1])
        if result.returncode or not path.is_file():raise ValueError('Actual window capture failed')
        record.update(captured=True,path=str(path),purpose='operator_display_only')
    except Exception as error:record.update(captured=False,error=str(error)[:200])
    finally:save('operator_capture.json',record)

health=request('health');ex=request('executor')['executor']
assert health['version']=='0.4.14' and ex['version']=='0.4.14'
assert ex['phase']=='idle' and not ex['quarantined'] and ex['connected']
assert ex['telemetry']['landed'] and not ex['telemetry']['apiControl']
save('before_trial.json',dict(runtime=health,executor=ex))
accepted=request('collision-attribution',{});save('collision_accepted.json',accepted)
job_id=accepted['jobId'];deadline=time.monotonic()+90
while time.monotonic()<deadline:
    job=request('collision-attribution');assert job['jobId']==job_id
    if not job['active'] or job['quarantined']:break
    time.sleep(.15)
else:raise TimeoutError('Read existing collision job; no retry')
save('collision_final.json',job)
assert job['state']=='succeeded' and job['restorationVerified'] is True
collision=request('collision-attribution/'+job_id+'/report');save('collision_report.json',collision)
base=request('base-admissions',dict(collisionId=job_id,artifactSha256=collision['artifactSha256']))
save('base_reference.json',base)
profile=request('horizontal-admissions',dict(baseProfileId=base['id'],artifactSha256=base['artifactSha256']))
save('horizontal_reference.json',profile)
ex=request('executor')['executor']
started=request('horizontal-trials',dict(profileId=profile['id'],artifactSha256=profile['artifactSha256'],
    expectedExecutorInstance=ex['instanceId']))
save('trial_accepted.json',started)
run_id=started['runId'];deadline=time.monotonic()+100;last=None;captured=False
with (FOLDER/'trial_poll.jsonl').open('x',encoding='utf-8') as stream:
    while time.monotonic()<deadline:
        state=request('horizontal-trials/current');assert state['runId']==run_id
        phase=(state['state'],state.get('horizontalStatus',{}).get('phase'))
        if phase!=last:
            stream.write(json.dumps(state,ensure_ascii=False)+'\n');stream.flush();last=phase
            print(json.dumps(dict(runId=run_id,phase=phase,reason=state.get('reason'))),flush=True)
        if not captured and phase[1] in ('outbound_stopping','checkpoint'):
            captured=True;capture(state)
        if not state['active'] or state['quarantined']:break
        time.sleep(.12)
    else:raise TimeoutError('Read existing trial; never repeat or override')
save('trial_final.json',state)
save('trial_report.json',request('horizontal-trials/'+run_id+'/report'))
save('after_trial.json',dict(runtime=request('health'),executor=request('executor')['executor']))
if state['state']!='passed':raise RuntimeError('Trial did not pass: '+str(state.get('reason')))
