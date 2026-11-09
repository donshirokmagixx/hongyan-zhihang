"""Read an already-submitted task, without start/heartbeat/capture/control writes."""
import json
from pathlib import Path
import sys
import time
import urllib.request

FOLDER=Path(__file__).resolve().parent
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))
task_id=sys.argv[1]
assert task_id.startswith('observation-task-') and len(task_id)==49
url='http://127.0.0.1:5174/api/runtime/observation-tasks/'+task_id+'/report'
deadline=time.monotonic()+110;previous=None
with (FOLDER/'task_poll.jsonl').open('x',encoding='utf-8') as stream:
    while time.monotonic()<deadline:
        with HTTP.open(url,timeout=8) as response:value=json.load(response)
        assert value['task']['id']==task_id
        native=(value.get('execution') or {}).get('trial') or {}
        capture=value.get('observationCapture') or {}
        phase=(value['task']['state'],native.get('state'),(native.get('horizontalStatus') or {}).get('phase'),capture.get('state'))
        if phase!=previous:
            stream.write(json.dumps(value,ensure_ascii=False)+'\n');stream.flush();previous=phase
            print(json.dumps(dict(taskId=task_id,runId=value['task']['runId'],phase=phase,result=value['result'])),flush=True)
        if native.get('state') in ('passed','failed_landed','preflight_rejected','interrupted_landed','interrupted_scene_ended','quarantined') and capture.get('finalized'):
            break
        if value['task']['state'] in ('blocked','rejected'):
            break
        time.sleep(.25)
    else:raise TimeoutError('Inspect this exact task/run; never retry its start')
with (FOLDER/'task_before_reconcile.json').open('x',encoding='utf-8') as stream:
    json.dump(value,stream,ensure_ascii=False,indent=2)
if value['result']['motion']!='passed':raise RuntimeError('Native motion did not pass')
if value['result']['capture']!='captured_unverified':raise RuntimeError('Capture was not adopted')
assert value['result']['semanticMission']=='unknown'
