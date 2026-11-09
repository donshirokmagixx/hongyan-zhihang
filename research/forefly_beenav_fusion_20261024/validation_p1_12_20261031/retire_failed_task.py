"""One explicit scene-ended retirement; no SDK, replay, landing or API-release claim."""
import hashlib
import json
from pathlib import Path
import sys

FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.scene_retirement import retire_closed_scene
from autms_runtime.engine import Runtime

RUN='vertical-0f42c14fe79b404597c7f9748b10b077'
TASK='observation-task-a45f6977684a4952a21d2a4a0fe10d6d'
DATA=ROOT/'research/mainline_20261020/runtime_data'
closed=json.loads((FOLDER/'scene_close.json').read_text(encoding='utf-8'))
assert closed['completed'] and closed['sceneExitConfirmed'] and closed['runId']==RUN
assert closed['captureBefore']['usageRecovery']['workerExitConfirmed'] is True
raw=(DATA/'observation_tasks'/(TASK+'.json')).read_bytes()
(FOLDER/'task_before_scene_retirement.json').write_bytes(raw)
marker=(DATA/'vertical_trial_unresolved.json').read_bytes()
sha=hashlib.sha256(marker).hexdigest()
first=retire_closed_scene(ROOT,RUN,sha)
with (FOLDER/'scene_retirement.json').open('x',encoding='utf-8') as stream:json.dump(first,stream,ensure_ascii=False,indent=2)
event_path=DATA/'vertical_trials'/RUN/'events.jsonl'
after=event_path.read_bytes()
second=retire_closed_scene(ROOT,RUN,sha)
assert second['alreadyRetired'] and event_path.read_bytes()==after
runtime=Runtime(ROOT,DATA)
try:
    task=runtime.observation_tasks.reconcile(TASK)
    report=runtime.observation_tasks.report(TASK)
    assert task['state']=='reconciled'
    assert report['result']['motion']=='interrupted_scene_ended'
    assert report['result']['controlSession']=='unknown' and report['result']['semanticMission']=='unknown'
    assert not (DATA/'observation_task_dispatch_unresolved.json').exists()
    with (FOLDER/'failed_task_reconciled.json').open('x',encoding='utf-8') as stream:json.dump(report,stream,ensure_ascii=False,indent=2)
finally:runtime.close()
print(json.dumps(dict(retired=True,reconciled=True,runId=RUN,missionSuccess='unknown',apiReleaseConfirmed=False)))
