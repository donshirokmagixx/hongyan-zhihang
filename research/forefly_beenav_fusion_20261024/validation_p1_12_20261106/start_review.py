"""Start the record-viewing runtime/BFF only; no executor, scene or model service."""
import hashlib
import json
import os
from pathlib import Path
import shutil
import socket
import subprocess
import sys
import time
import urllib.request

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2]
sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import identity

DATA=ROOT/'research/mainline_20261020/runtime_data'
APP=ROOT/'uav_frontend_workspace/frontend_app'
TASK='observation-task-22ee3fd14ec7466e94cca9ce6ea63cdf'
RUN='vertical-ed66cab6882046958ca15cad6ab45c7a'
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def get(url):
    with HTTP.open(url,timeout=5) as response:return json.load(response)

def occupied(port):
    with socket.socket() as sock:
        sock.settimeout(.3)
        return sock.connect_ex(('127.0.0.1',port))==0

def wait(url,check,seconds=30):
    deadline=time.monotonic()+seconds
    while time.monotonic()<deadline:
        try:
            value=get(url)
            if check(value):return value
        except (OSError,ValueError):pass
        time.sleep(.2)
    raise TimeoutError('Record-viewing service did not become ready')

state=dict(scope='record_viewing_only',newFlight=False,newCapture=False,modelCalls=False,
           beforePorts={str(p):occupied(p) for p in (5174,5180,5181,5182,41451)},started={})
if any(state['beforePorts'].values()):
    raise RuntimeError('A service already occupies a research port; inspect its identity before continuing')
before={}
for label,path in [('task',DATA/'observation_tasks'/(TASK+'.json')),
                   ('marker',DATA/'observation_task_dispatch_unresolved.json'),
                   ('native',DATA/'vertical_trials'/RUN/'state.json'),
                   ('capture',DATA/'motion_captures'/RUN/'state.json')]:
    raw=path.read_bytes()
    (FOLDER/(label+'_before.json')).write_bytes(raw)
    before[label]=hashlib.sha256(raw).hexdigest()
state['sourceSha256']=before
env=dict(os.environ,PYTHONIOENCODING='utf-8',AUTMS_RESEARCH_MODE='1',AUTMS_RUNTIME_URL='http://127.0.0.1:5180')
flags=getattr(subprocess,'CREATE_NO_WINDOW',0)|getattr(subprocess,'CREATE_NEW_PROCESS_GROUP',0)

def launch(name,args,cwd):
    with (FOLDER/(name+'.stdout.log')).open('wb') as out,(FOLDER/(name+'.stderr.log')).open('wb') as err:
        child=subprocess.Popen(args,cwd=str(cwd),env=env,stdin=subprocess.DEVNULL,stdout=out,stderr=err,creationflags=flags)
    state['started'][name]=dict(processIdentity=identity(child.pid),commandKind=name)
    (FOLDER/'review_services.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')

launch('runtime',[sys.executable,'-m','autms_runtime.server','--workspace',str(ROOT),'--data-root',str(DATA)],ROOT)
health=wait('http://127.0.0.1:5180/api/runtime/health',lambda h:h.get('service')=='autms-research-runtime' and h.get('version')=='0.4.16')
assert Path(health['workspace']).resolve()==ROOT
state['runtimeInstance']=health['instanceId']
node=shutil.which('node')
if not node:raise RuntimeError('Node executable was not found')
launch('web',[node,str(APP/'node_modules/vite/bin/vite.js'),'--host','127.0.0.1','--port','5174','--strictPort'],APP)
bridge=wait('http://127.0.0.1:5174/api/runtime/bridge',lambda b:b.get('researchMode') is True)
proxied=get('http://127.0.0.1:5174/api/runtime/health')
assert proxied['instanceId']==health['instanceId']
state.update(ready=True,url='http://127.0.0.1:5174/mission-report?source=observation_task&view=replay&taskId='+TASK+'&runId='+RUN)
(FOLDER/'review_services.json').write_text(json.dumps(state,ensure_ascii=False,indent=2),encoding='utf-8')
print(json.dumps(dict(ready=True,scope=state['scope'],url=state['url'])))
