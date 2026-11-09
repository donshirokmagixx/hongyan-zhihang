"""One simulation admission and bounded trial; never retry a mutation on timeout."""
import json
import importlib.util
from datetime import datetime,timezone
from pathlib import Path
import subprocess
import time
import urllib.request

FOLDER=Path(__file__).resolve().parent
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
BASE='http://127.0.0.1:5174/api/runtime/'

def request(route,value=None):
    req=urllib.request.Request(BASE+route,data=None if value is None else json.dumps(value).encode(),
        headers={'Content-Type':'application/json'})
    with HTTP.open(req,timeout=20) as reply:return json.load(reply)

def save(name,value):
    with (FOLDER/name).open('x',encoding='utf-8') as stream:json.dump(value,stream,ensure_ascii=False,indent=2)

def capture_operator_view(state):
    """Window pixels only; never use a desktop capture as completion evidence."""
    record=dict(runId=state['runId'],phase=state['state'],recordedAt=datetime.now(timezone.utc).isoformat(),
        sensorTimestampNs=state['lastTelemetry']['sensorTimestampNs'],acceptedAsCompletionEvidence=False)
    try:
        workspace=FOLDER.parents[3]
        spec=importlib.util.spec_from_file_location('display',workspace/'scripts/present_airsim_window.py')
        display=importlib.util.module_from_spec(spec);spec.loader.exec_module(display)
        window=display.inspect_window(workspace,False);record['window']=window
        if not window['foregroundIsScene']:
            record.update(captured=False,reason='scene_window_not_foreground');return
        command='''Add-Type -TypeDefinition 'using System; using System.Runtime.InteropServices; public static class TrialDpi { [DllImport("user32.dll")] public static extern IntPtr SetThreadDpiAwarenessContext(IntPtr context); }'
[TrialDpi]::SetThreadDpiAwarenessContext([IntPtr](-4)) | Out-Null
& 'C:/Users/35128/.codex/skills/screenshot/scripts/take_screenshot.ps1' -Mode temp -WindowHandle '''+str(window['windowHandle'])
        result=subprocess.run(['powershell','-NoProfile','-ExecutionPolicy','Bypass','-Command',command],
            capture_output=True,text=True,timeout=5,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        lines=result.stdout.strip().splitlines();path=Path(lines[-1]) if lines else None
        if result.returncode or path is None or not path.is_file():raise ValueError('Window capture failed')
        record.update(captured=True,path=str(path),purpose='operator_display_only')
    except Exception as error:record.update(captured=False,error=type(error).__name__+': '+str(error)[:200])
    finally:save('operator_capture.json',record)

health=request('health');ex=request('executor')['executor']
assert health['version']=='0.4.13' and ex['version']=='0.4.13'
assert ex['phase']=='idle' and not ex['quarantined']
assert ex['telemetry']['landed'] and not ex['telemetry']['apiControl']
save('before_trial.json',dict(runtime=health,executor=ex))

# Persist each accepted identity before polling. An exception ends this script;
# read the existing job/status before considering any subsequent operation.
accepted=request('collision-attribution',{});save('collision_accepted.json',accepted)
job_id=accepted['jobId'];deadline=time.monotonic()+90
while time.monotonic()<deadline:
    job=request('collision-attribution')
    assert job['jobId']==job_id
    if not job['active'] or job['quarantined']:break
    time.sleep(.15)
else:raise TimeoutError('Read collision status; do not resubmit')
save('collision_final.json',job)
assert job['state']=='succeeded' and job['restorationVerified'] is True
collision=request('collision-attribution/'+job_id+'/report');save('collision_report.json',collision)
profile=request('base-admissions',dict(collisionId=job_id,artifactSha256=collision['artifactSha256']))
save('profile_reference.json',profile)
executor=request('executor')['executor']
started=request('vertical-trials',dict(profileId=profile['id'],artifactSha256=profile['artifactSha256'],
    expectedExecutorInstance=executor['instanceId']))
save('trial_accepted.json',started)
run_id=started['runId'];deadline=time.monotonic()+100;last=None;display_captured=False
with (FOLDER/'trial_poll.jsonl').open('x',encoding='utf-8') as stream:
    while time.monotonic()<deadline:
        state=request('vertical-trials/current');assert state['runId']==run_id
        if state['state']!=last:
            stream.write(json.dumps(state,ensure_ascii=False)+'\n');stream.flush();last=state['state']
            print(json.dumps(dict(runId=run_id,state=last,result=state['result'],reason=state.get('reason'))),flush=True)
        if not display_captured and state['state']=='stopping' and state['targetReached']:
            display_captured=True;capture_operator_view(state)
        if not state['active'] or state['quarantined']:break
        time.sleep(.15)
    else:raise TimeoutError('Read existing vertical trial; do not repeat or override')
save('trial_final.json',state)
save('trial_report.json',request('vertical-trials/'+run_id+'/report'))
save('after_trial.json',dict(runtime=request('health'),executor=request('executor')['executor']))
if state['state']!='passed':raise RuntimeError('Trial did not pass: '+str(state.get('reason')))
