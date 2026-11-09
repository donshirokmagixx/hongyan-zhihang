"""Close our exact simulation window, then stop only its pinned backend owners.

No SDK or flight RPC is used. Does not claim a landing or API release. The
separate retirement verifier must still prove scene absence and both locks.
"""
import ctypes
from ctypes import wintypes
import importlib.util
import json
from pathlib import Path
import sys
import time
import urllib.request
FOLDER=Path(__file__).resolve().parent;ROOT=FOLDER.parents[2];sys.path.insert(0,str(ROOT))
from autms_runtime.process_identity import ProcessHandle
from autms_runtime.vertical_guard import _binding
HTTP=urllib.request.build_opener(urllib.request.ProxyHandler({}))

def get(port,prefix):
    with HTTP.open('http://127.0.0.1:'+str(port)+'/api/'+prefix+'/health',timeout=3) as reply:return json.load(reply)

record=dict(scope='exact_owned_simulation_window_close_only',flightControlApplied=False,nativeGroundVerified=False,apiReleaseConfirmed=False)
with (FOLDER/'scene_close.json').open('x',encoding='utf-8') as output:
    handles=[]
    try:
        runtime=get(5180,'runtime');executor=get(5182,'executor')
        marker=ROOT/'research/mainline_20261020/runtime_data/vertical_trial_unresolved.json'
        state=json.loads(marker.read_text(encoding='utf-8'));binding=_binding(state['grant']['binding'])
        assert state['runId']=='vertical-0f42c14fe79b404597c7f9748b10b077' and state['state']=='quarantined'
        assert executor['instanceId']==binding['executorInstance'] and executor['quarantined']
        assert not runtime['activeMissionId'] and not runtime['activeCameraJobId'] and not runtime['maintenance']
        assert runtime['version']=='0.4.16' and executor['version']=='0.4.16'
        capture=json.loads((ROOT/'research/mainline_20261020/runtime_data/motion_captures'/state['runId']/'state.json').read_text(encoding='utf-8'))
        assert capture['finalized'] and capture['usageRecovery']['state']=='reconciled' and capture['usageRecovery']['workerExitConfirmed']
        assert capture['usage']['sensorFrameRequests']==0 and capture['usage']['acceptedObservations']==0
        record.update(runtimeBefore=runtime,executorBefore=executor,runId=state['runId'],captureBefore=capture)
        for name,health,expected_exe in [('runtime',runtime,'C:/Users/35128/AppData/Local/Programs/Python/Python311/python.exe'),
                ('executor',executor,'E:/anaconda/envs/airsim_drl/python.exe')]:
            handle=ProcessHandle(health['pid'],terminate=True);identity=handle.identity();handles.append((name,handle,identity))
            assert Path(identity['executable']).resolve()==Path(expected_exe).resolve()
            assert Path(health['workspace']).resolve()==ROOT
        spec=importlib.util.spec_from_file_location('display',ROOT/'scripts/present_airsim_window.py')
        display=importlib.util.module_from_spec(spec);spec.loader.exec_module(display)
        window=display.inspect_window(ROOT,False);scene=window['sceneProcessIdentity']
        assert _binding(dict(binding,sceneGeneration=scene))==binding
        with ProcessHandle(scene['pid']) as scene_handle:
            assert scene_handle.identity()==scene
            api=ctypes.WinDLL('user32',use_last_error=True)
            api.GetWindowThreadProcessId.argtypes=[wintypes.HWND,ctypes.POINTER(wintypes.DWORD)]
            pid=wintypes.DWORD();api.GetWindowThreadProcessId(window['windowHandle'],ctypes.byref(pid))
            assert pid.value==scene['pid']
            api.PostMessageW.argtypes=[wintypes.HWND,wintypes.UINT,wintypes.WPARAM,wintypes.LPARAM]
            assert api.PostMessageW(window['windowHandle'],0x0010,0,0)
            deadline=time.monotonic()+10
            while not scene_handle.exited() and time.monotonic()<deadline:time.sleep(.1)
            if not scene_handle.exited():raise TimeoutError('Scene did not close; no force termination')
        record.update(sceneWindow=window,sceneExitConfirmed=True)
        # The world is gone. No process may replay an old command while locks are retired.
        for name,handle,identity in handles:
            assert record['sceneExitConfirmed']  # Pinned handles retain the original process generation.
            
            if not handle.exited():handle.terminate(identity)
            record[name+'Stopped']=identity
        record['completed']=True
    except Exception as error:
        record.update(completed=False,error=type(error).__name__+': '+str(error));raise
    finally:
        for _,handle,_ in handles:handle.close()
        json.dump(record,output,ensure_ascii=False,indent=2)
print(json.dumps(dict(completed=record['completed'],sceneExitConfirmed=record.get('sceneExitConfirmed'))))
