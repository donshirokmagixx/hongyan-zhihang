"""Real ledger/session process-death audit in disposable data; no AirSim.

Run from E:/AUTMS with Python 3.11. It starts only its own Python parent and
read-only fake worker, kills the exact parent Popen object after request commit,
and waits for the worker's stdin EOF exit. It does not exercise Runtime HTTP or
any simulator SDK call. Every child is generation-bound and cleaned in finally.
"""
import argparse
import copy
from datetime import datetime, timezone
import hashlib
import json
import os
from pathlib import Path
import shutil
import subprocess
import sys
import tempfile
import time

FOLDER=Path(__file__).resolve().parent
ROOT=FOLDER.parents[3]
if str(ROOT) not in sys.path:sys.path.insert(0,str(ROOT))

from autms_runtime.data_lock import DataLock,lock_available
from autms_runtime.motion_capture_ledger import MotionCaptureLedger
from autms_runtime.motion_capture_session import MotionCaptureSession
from autms_runtime.process_identity import ProcessHandle
from autms_runtime.vertical_guard import _binding

RUN='vertical-'+'e'*32
OWNER='interruption-parent-a'
WORKER='interruption-worker-a'
REQUEST='interruption-request-a'
PARTIAL=b'known-partial-rgb-not-completion-evidence\n'
OBS='obs-'+'f'*32


def encoded(value):
    return json.dumps(value,ensure_ascii=False,allow_nan=False,indent=2).encode('utf-8')


def read(path):return json.loads(path.read_text(encoding='utf-8'))


def write(path,value):
    with Path(path).open('xb') as stream:stream.write(encoded(value));stream.flush();os.fsync(stream.fileno())


def binding():
    return _binding(dict(executorInstance='synthetic-executor-no-rpc',runId=RUN,commandId='synthetic-command',
        planSha256='a'*64,sceneGeneration=dict(pid=1234,creationTicks='1',executable=str(Path(sys.executable).resolve()))))


def worker_mode(data):
    folder=data/'motion_captures'/RUN
    activation=json.loads(sys.stdin.readline())
    if activation!=dict(kind='activate',workerId=WORKER):raise ValueError('Activation mismatch')
    with DataLock(folder/'capture.lock'):
        print(json.dumps(dict(kind='ready',workerId=WORKER,pid=os.getpid(),runId=RUN,ownerInstance=OWNER)),flush=True)
        trace=[]
        for line in sys.stdin:
            request=json.loads(line)
            if request['requestId']!=REQUEST:raise ValueError('Unexpected request identity')
            trace.append(dict(kind='request_received',requestId=request['requestId']))
            write(data/'worker_received.json',dict(pid=os.getpid(),requestIds=[row['requestId'] for row in trace]))
            observations=folder/'observations'/OBS;observations.mkdir(parents=True,exist_ok=False)
            (observations/'rgb.png.tmp').write_bytes(PARTIAL)
            # No response: the parent should be killed while its capture is in flight.
        write(data/'worker_eof.json',dict(pid=os.getpid(),reason='stdin_eof',requestIds=[row['requestId'] for row in trace],
                                       captureRequests=len(trace),sdkCalls=0,controlApplied=False))


def parent_mode(data):
    ledger=MotionCaptureLedger(data,OWNER)
    ledger.reserve(RUN,binding(),dict(maxFrames=1,maxArtifactBytes=8388608,maxRequestSeconds=1.))
    session=MotionCaptureSession(ROOT,data,RUN,OWNER,WORKER,
        lambda identity:ledger.register_worker(RUN,WORKER,identity),
        command=[sys.executable,str(Path(__file__).resolve()),'--worker','--data-root',str(data)])
    try:
        session.prepare()
        window=dict(windowId='interruption-window-a',binding=binding(),runtimeDeadlineMonotonic=time.monotonic()+.99,
            origin=dict(x=0.,y=0.,z=0.),anchorZ=-2.8,settingsSha256='b'*64,openedSensorTimestampNs='1')
        ledger.request(RUN,REQUEST,window)
        # The fake worker performs no SDK reads, so a context run binding suffices.
        session.capture(dict(runId=RUN),window,8388608,.95,REQUEST)
        raise AssertionError('Fake worker must not send a response')
    finally:
        # This is intentionally not reached when the orchestrator kills this parent.
        stats=session.close()
        write(data/'parent_unexpected_finally.json',stats)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    parser.add_argument('--parent',action='store_true');parser.add_argument('--worker',action='store_true')
    parser.add_argument('--data-root')
    args=parser.parse_args()
    if args.parent:return parent_mode(Path(args.data_root).resolve())
    if args.worker:return worker_mode(Path(args.data_root).resolve())
    if os.name!='nt':raise ValueError('This audit verifies Windows process handles')
    output=FOLDER/('run-'+datetime.now(timezone.utc).strftime('%Y%m%dT%H%M%SZ'))
    output.mkdir(parents=True,exist_ok=False)
    # Every temporary deletion is confined to this explicitly checked audit root.
    temporary=tempfile.TemporaryDirectory(prefix='sandbox-',dir=str(output))
    data=Path(temporary.name).resolve();data.relative_to(output.resolve())
    parent=None;worker_handle=None;parent_handle=None;result=dict(
        scope='real_ledger_session_parent_death_only',runtimeHttpExercised=False,simulatorSdkCalls=0,
        mainDataModified=False,mainServiceModified=False,controlApplied=False,checks={})
    stdout_file=(output/'parent.stdout.log').open('wb');stderr_file=(output/'parent.stderr.log').open('wb')
    try:
        parent=subprocess.Popen([sys.executable,str(Path(__file__).resolve()),'--parent','--data-root',str(data)],
            cwd=str(ROOT),stdout=stdout_file,stderr=stderr_file,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        parent_handle=ProcessHandle(parent.pid,terminate=True)
        parent_identity=parent_handle.identity()
        folder=data/'motion_captures'/RUN;partial=folder/'observations'/OBS/'rgb.png.tmp'
        deadline=time.monotonic()+12
        while time.monotonic()<deadline:
            # Pin the worker generation as soon as its committed identity exists,
            # even if a later request/startup barrier fails.
            projection=folder/'state.json'
            if worker_handle is None and projection.exists():
                projected=read(projection)
                if projected.get('worker'):
                    identity=projected['worker']['processIdentity']
                    worker_handle=ProcessHandle(identity['pid'],terminate=True)
                    if worker_handle.identity()!=identity:raise ValueError('Fake worker generation changed')
                    result['workerIdentity']=copy.deepcopy(identity)
            if parent.poll() is not None:raise RuntimeError('Test parent exited before interruption barrier')
            if partial.exists() and (data/'worker_received.json').exists():break
            time.sleep(.005)
        else:raise TimeoutError('Fake worker did not reach in-flight capture barrier')
        ledger=MotionCaptureLedger(data,'auditor-before-kill')
        before=ledger.read(RUN)
        identity=before['worker']['processIdentity']
        if worker_handle is None:raise ValueError('Worker generation was not pinned before the request barrier')
        if worker_handle.identity()!=identity:raise ValueError('Fake worker generation changed')
        if worker_handle.exited():raise ValueError('Fake worker already exited')
        marker_before=(data/'motion_capture_unresolved.json').read_bytes()
        write(output/'before_interruption.json',before)
        (output/'marker_before.json').write_bytes(marker_before)
        result['checks']['request_charged_before_send']=before['request']['requestId']==REQUEST and before['usage']['sensorFrameRequests']==1
        result['checks']['identity_registered_before_request']=before['worker']['processIdentity']==identity
        result['checks']['real_worker_lock_held']=not lock_available(folder/'capture.lock')
        result['checks']['real_worker_request_once']=read(data/'worker_received.json')['requestIds']==[REQUEST]
        result['parentIdentity']=parent_identity;result['workerIdentity']=copy.deepcopy(identity)
        # Popen retains the exact process handle from creation; no name-based kill.
        parent.terminate();parent.wait(timeout=5)
        result['checks']['exact_parent_exited']=parent_handle.exited()
        deadline=time.monotonic()+8
        while not worker_handle.exited() and time.monotonic()<deadline:time.sleep(.02)
        if not worker_handle.exited():raise TimeoutError('Fake worker did not exit after parent stdin EOF')
        result['checks']['worker_eof_exit_confirmed']=read(data/'worker_eof.json')['reason']=='stdin_eof'
        result['checks']['worker_did_not_replay']=read(data/'worker_eof.json')['requestIds']==[REQUEST]
        result['checks']['parent_cleanup_did_not_run']=not (data/'parent_unexpected_finally.json').exists()
        restarted=MotionCaptureLedger(data,'restarted-runtime-b')
        recovered=restarted.reconcile(RUN)
        write(output/'after_recovery.json',recovered)
        before_repeat=(folder/'events.jsonl').read_bytes();before_state=(folder/'state.json').read_bytes()
        repeat=restarted.reconcile(RUN)
        write(output/'repeat_recovery.json',repeat)
        result['checks']['request_cost_preserved_once']=recovered['usage']['sensorFrameRequests']==1
        result['checks']['partial_bytes_charged']=recovered['usage']['artifactBytes']==len(PARTIAL)
        result['checks']['orphan_not_adopted']=recovered['packet'] is None and recovered['usage']['acceptedObservations']==0 and recovered['usage']['partialArtifacts']==1
        result['checks']['reconciled_without_capture']=recovered['state']=='unconfirmed' and recovered['usageRecovery']['state']=='reconciled' and recovered['missionSuccess']=='unknown'
        result['checks']['worker_lock_released']=lock_available(folder/'capture.lock')
        result['checks']['capture_marker_released']=not (data/'motion_capture_unresolved.json').exists() and restarted.pending()==[]
        result['checks']['repeat_is_byte_idempotent']=repeat==recovered and before_repeat==(folder/'events.jsonl').read_bytes() and before_state==(folder/'state.json').read_bytes()
        snapshot=output/'temporary_snapshot';snapshot.mkdir()
        for source in sorted(data.rglob('*')):
            if source.is_file():
                source.resolve().relative_to(data)
                target=snapshot/source.relative_to(data);target.parent.mkdir(parents=True,exist_ok=True);shutil.copyfile(str(source),str(target))
        result['usage']=recovered['usage'];result['recovery']=recovered['usageRecovery']
        result['journalEvents']=len(before_repeat.splitlines());result['requestId']=REQUEST
        result['markerBeforeSha256']=hashlib.sha256(marker_before).hexdigest()
        result['journalAfterSha256']=hashlib.sha256(before_repeat).hexdigest()
        result['passed']=all(result['checks'].values())
        if not result['passed']:raise AssertionError('One or more interruption checks failed')
    except Exception as error:
        result.update(passed=False,error=type(error).__name__+': '+str(error));raise
    finally:
        cleanup=[]
        if parent is not None and parent.poll() is None:
            parent.terminate();parent.wait(timeout=5);cleanup.append('exact_parent_cleanup')
        if worker_handle is not None:
            if not worker_handle.exited():
                worker_handle.terminate(result['workerIdentity']);cleanup.append('exact_worker_cleanup')
            result['workerFinalExitConfirmed']=worker_handle.exited();worker_handle.close()
        if parent_handle is not None:
            result['parentFinalExitConfirmed']=parent_handle.exited();parent_handle.close()
        stdout_file.close();stderr_file.close()
        result['cleanup']=cleanup
        write(output/'result.json',result)
        data.relative_to(output.resolve());temporary.cleanup()
    print(json.dumps(dict(passed=result['passed'],checks=len(result['checks']),file=str(output/'result.json'))))


if __name__=='__main__':main()
