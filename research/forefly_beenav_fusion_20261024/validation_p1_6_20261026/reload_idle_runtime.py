"""Finalize this unreleased 0.4.6 patch in the identified idle runtime only."""
import json
from pathlib import Path
import subprocess
import sys
import time
import uuid

ROOT=Path(__file__).resolve().parents[3]
sys.path.insert(0,str(ROOT))
from autms_runtime.idle_upgrade import read_service,validate_health
from autms_runtime.maintenance import marker_path,write_marker
from autms_runtime.process_identity import ProcessHandle

if __name__=='__main__':
    python=Path.home()/'AppData/Local/Programs/Python/Python311/python.exe'
    folder=Path(__file__).resolve().parent
    marker=marker_path(ROOT)
    if marker.exists(): raise ValueError('Maintenance is already owned')
    state=dict(jobId=uuid.uuid4().hex,workspace=str(ROOT),targetVersion='0.4.6',phase='checking',
        scope='final patch reload of identified idle runtime; executor/scene/perception retained')
    write_marker(ROOT,state)
    stopped=False
    try:
        before=read_service('runtime')
        if any((marker.parent/name).exists() for name in ('execution_unresolved.json','camera_unresolved.json')):
            raise ValueError('Unresolved control marker remains')
        validate_health(ROOT,'runtime',before)
        validate_health(ROOT,'executor',read_service('executor'))
        if not before.get('maintenance') or read_service('runtime','executor').get('activeDiagnosticId'):
            raise ValueError('Maintenance barrier or idle diagnostic check failed')
        with ProcessHandle(before['pid'],terminate=True) as process:
            identity=process.identity()
            if Path(identity['executable']).resolve()!=python.resolve(): raise ValueError('Foreign interpreter')
            fresh=read_service('runtime');validate_health(ROOT,'runtime',fresh)
            if any(fresh[k]!=before[k] for k in ('pid','instanceId','version')): raise ValueError('Instance changed')
            state.update(before=before,processIdentity=identity,phase='restarting')
            write_marker(ROOT,state)
            (folder/'idle_runtime_reload.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
            process.terminate(identity);stopped=True
        with (folder/'final_runtime.stdout.log').open('wb') as out,(folder/'final_runtime.stderr.log').open('wb') as err:
            child=subprocess.Popen([str(python),'-m','autms_runtime.server','--workspace',str(ROOT)],
                cwd=ROOT,stdin=subprocess.DEVNULL,stdout=out,stderr=err,
                creationflags=subprocess.CREATE_NO_WINDOW|subprocess.CREATE_NEW_PROCESS_GROUP)
        deadline=time.monotonic()+18
        while True:
            try:
                after=read_service('runtime')
                if after['pid']==child.pid: break
            except OSError: pass
            if time.monotonic()>=deadline: raise TimeoutError('New runtime health not ready')
            time.sleep(.2)
        validate_health(ROOT,'runtime',after)
        validate_health(ROOT,'executor',read_service('executor'))
        if json.loads(marker.read_text(encoding='utf-8'))['jobId']!=state['jobId']: raise ValueError('Maintenance owner changed')
        marker.unlink()
        state.update(after=read_service('runtime'),phase='ready')
        (folder/'idle_runtime_reload.json').write_text(json.dumps(state,indent=2),encoding='utf-8')
        print(json.dumps(dict(beforePid=before['pid'],afterPid=child.pid,version=after['version'],maintenance=False)))
    except Exception:
        if not stopped and marker.exists() and json.loads(marker.read_text(encoding='utf-8')).get('jobId')==state['jobId']:
            marker.unlink()
        raise
