"""One-off repair of this recorded ground-camera fault; never a general upgrade.

Refuses any other job, active capture, flight diagnostic, API owner, or moving
vehicle. The replacement executor loads quarantine and replays no commands.
Restoration requires a separate explicit HTTP recovery after its health check.
"""
import json
from pathlib import Path
import subprocess
import sys
import time
import urllib.request

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import ProcessHandle
from autms_runtime.store import Store
from autms_runtime.capture_recovery import worker_exit_reasons

FOLDER=Path(__file__).resolve().parent
MID='mission-ca47cfcb785d4e6a9308a73bf3866a40'
JID='camera-737ffc15b6bb421d9ff36f7fa3883b5f'
PYTHON=Path('E:/anaconda/envs/airsim_drl/python.exe').resolve()
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
def health():
    with HTTP.open('http://127.0.0.1:5182/api/executor/health',timeout=4) as response:
        return json.load(response)
def guard(h,store):
    t=h.get('telemetry',{})
    job=h.get('cameraJob',{})
    if (h.get('service')!='autms-executor' or Path(h.get('workspace','')).resolve()!=ROOT or
        h.get('diagnosticId') or h.get('phase')!='idle' or h.get('quarantined') or
        not h.get('connected') or not h.get('cameraQuarantined') or
        h.get('activeCameraJobId')!=JID or job.get('id')!=JID or job.get('state')!='quarantined' or
        t.get('landed') is not True or t.get('apiControl') is not False or t.get('speed')!=0 or
        store.active_diagnostic() or store.active_camera_job()!=JID or store.active()!=MID):
        raise ValueError('Only the recorded stationary, quarantined camera fault can be repaired')
    record=store.get(MID)
    if record['state']!='failed' or record['usage']['sensorFrameRequests']!=0 or worker_exit_reasons(store,record):
        raise ValueError('Original capture must be stopped and must have sent no sensor requests')

if __name__=='__main__':
    store=Store(ROOT/'research/mainline_20261020/runtime_data')
    before=health();guard(before,store)
    with ProcessHandle(before['pid'],terminate=True) as process:
        identity=process.identity()
        if Path(identity['executable']).resolve()!=PYTHON:
            raise ValueError('Unexpected executable')
        fresh=health();guard(fresh,store)
        if any(fresh[k]!=before[k] for k in ('pid','instanceId','version')):
            raise ValueError('Executor instance changed')
        record=dict(before=before,processIdentity=identity,scope='identified quarantined executor only; scene retained')
        target=FOLDER/'quarantined_executor_restart.json'
        target.write_text(json.dumps(record,indent=2),encoding='utf-8')
        process.terminate(identity)
    with (FOLDER/'recovery_executor.stdout.log').open('wb') as out,(FOLDER/'recovery_executor.stderr.log').open('wb') as err:
        child=subprocess.Popen([str(PYTHON),'-m','autms_runtime.executor_server','--workspace',str(ROOT)],
            cwd=ROOT,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
            creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
    deadline=time.monotonic()+18
    while True:
        try:
            after=health()
            if after['pid']==child.pid and after['connected']:
                guard(after,store)
                break
        except OSError:
            pass
        if time.monotonic()>=deadline: raise TimeoutError('Replacement executor health not ready; quarantine retained')
        time.sleep(.2)
    record.update(after=after,replayedCommands=False)
    target.write_text(json.dumps(record,indent=2),encoding='utf-8')
    print(json.dumps(dict(beforePid=before['pid'],afterPid=after['pid'],quarantined=True,replayedCommands=False)))
