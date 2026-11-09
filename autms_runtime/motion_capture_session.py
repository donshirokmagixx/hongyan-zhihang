"""Bounded parent-side process transport for one airborne read-only RGBD request.

Used by the runtime's background observer, never by the flight-control tick.
Activation follows committed process registration. Timeouts never restart or
replay a request, and process exit is distinct from artifact adoption.
"""
import copy
import json
import math
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

from .budgets import StorageBudgetExceeded
from .motion_capture_worker import output_folder, _id, _run, MAX_ARTIFACT_BYTES
from .process_identity import ProcessHandle


class MotionCaptureSession:
    def __init__(self,workspace,data_root,run_id,owner_instance,worker_id,on_spawn,*,
                 command=None,ready_timeout=8.,on_ready=None):
        self.workspace=Path(workspace).resolve();self.data_root=Path(data_root).resolve();self.run_id=_run(run_id)
        self.owner_instance=_id(owner_instance,'runtime owner');self.worker_id=_id(worker_id,'worker ID')
        if not callable(on_spawn):raise ValueError('Committed worker registration callback is required')
        if type(ready_timeout) not in (int,float) or not math.isfinite(ready_timeout) or not .1<=ready_timeout<=15:
            raise ValueError('Bounded readiness timeout required')
        self.on_spawn=on_spawn;self.on_ready=on_ready;self.ready_timeout=float(ready_timeout);self.command=command
        self.folder=output_folder(self.data_root,self.run_id);self.process=None;self.handle=None;self.process_identity=None
        self.reader=None;self.responses=queue.Queue(maxsize=1);self.inflight=threading.Lock();self.close_lock=threading.Lock()
        self.closed=False;self.prepared=False;self.protocol_fault=None;self.request_id=None
        self.stats=dict(processStarts=0,requests=0,replies=0,queueCapacity=1,queueOverflows=0,
            exitConfirmed=False,workerPid=None,workerId=self.worker_id,runId=self.run_id,
            ownerInstance=self.owner_instance,processIdentity=None,bytesObserved=0,scope='motion_trial_read_only_capture')

    def _response(self,deadline):
        while True:
            if self.protocol_fault:raise RuntimeError(self.protocol_fault)
            remaining=deadline-time.monotonic()
            if remaining<=0:raise TimeoutError('Motion capture response deadline expired')
            try:return self.responses.get(timeout=min(.05,remaining))
            except queue.Empty:
                if self.process.poll() is not None:raise RuntimeError('Motion capture worker exited before replying')

    def prepare(self):
        if self.closed:raise RuntimeError('Motion capture session is closed; no restart')
        if self.prepared:return copy.deepcopy(self.stats)
        if not self.inflight.acquire(blocking=False):raise ValueError('Motion capture session already has an operation in flight')
        try:
            if self.process is not None:raise RuntimeError('Motion capture process already started; no retry')
            args=self.command or [r'E:\anaconda\envs\airsim_drl\python.exe','-m','autms_runtime.motion_capture_worker',
                '--workspace',str(self.workspace),'--data-root',str(self.data_root),'--run-id',self.run_id,
                '--owner-instance',self.owner_instance,'--worker-id',self.worker_id]
            self.folder.mkdir(parents=True,exist_ok=True)
            with (self.folder/'capture-worker.stderr.log').open('a',encoding='utf-8') as errors:
                self.process=subprocess.Popen(args,cwd=str(self.workspace),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                    stderr=errors,text=True,encoding='utf-8',bufsize=1,creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
            self.stats.update(processStarts=1,workerPid=self.process.pid)
            # Keep this generation-bound handle across registration, activation and shutdown.
            self.handle=ProcessHandle(self.process.pid,terminate=True);self.process_identity=self.handle.identity()
            self.stats['processIdentity']=copy.deepcopy(self.process_identity)
            self.on_spawn(copy.deepcopy(self.process_identity))
            def read_responses():
                try:
                    for line in iter(lambda:self.process.stdout.readline(2000000),''):
                        if not line.endswith('\n'):raise ValueError('Motion capture protocol line is truncated or oversized')
                        value=json.loads(line)
                        if not isinstance(value,dict):raise ValueError('Motion capture protocol object required')
                        try:self.responses.put_nowait(value)
                        except queue.Full:
                            self.stats['queueOverflows']+=1;raise ValueError('Unexpected extra response; bounded queue full')
                except Exception as error:self.protocol_fault=type(error).__name__+': '+str(error)[:240]
            self.reader=threading.Thread(target=read_responses,daemon=True);self.reader.start()
            self.process.stdin.write(json.dumps(dict(kind='activate',workerId=self.worker_id))+'\n');self.process.stdin.flush()
            ready=self._response(time.monotonic()+self.ready_timeout)
            expected=dict(kind='ready',workerId=self.worker_id,pid=self.process.pid,runId=self.run_id,ownerInstance=self.owner_instance)
            if ready!=expected:raise ValueError('Motion capture worker readiness identity mismatch')
            self.prepared=True
            if self.on_ready:self.on_ready()
            return copy.deepcopy(self.stats)
        except Exception:
            self.close();raise
        finally:self.inflight.release()

    def capture(self,context,window,max_artifact_bytes,timeout_seconds,request_id):
        if self.closed or not self.prepared:raise RuntimeError('Motion capture session must be ready and open')
        if self.request_id is not None:raise ValueError('One motion capture request only; no retries')
        _id(request_id,'request ID')
        if not isinstance(context,dict) or context.get('runId')!=self.run_id:raise ValueError('Motion capture context run mismatch')
        if not isinstance(window,dict) or window.get('binding',{}).get('runId')!=self.run_id:raise ValueError('Motion capture window run mismatch')
        if (type(timeout_seconds) not in (int,float) or not math.isfinite(timeout_seconds) or not 0<timeout_seconds<=1.):
            raise ValueError('Capture timeout must be within the one-second observation window')
        if type(max_artifact_bytes) is not int or not 1<=max_artifact_bytes<=MAX_ARTIFACT_BYTES:
            raise StorageBudgetExceeded('artifact_budget_exhausted: invalid remaining budget')
        if not self.inflight.acquire(blocking=False):raise ValueError('No motion capture request backlog is allowed')
        try:
            if self.protocol_fault or self.process.poll() is not None:raise RuntimeError(self.protocol_fault or 'Motion capture worker exited; no restart')
            # The caller persisted this ID before entering; once sent it is never reused.
            self.request_id=request_id
            request=dict(requestId=request_id,context=context,window=window,maxArtifactBytes=max_artifact_bytes)
            raw=json.dumps(request,allow_nan=False)
            if len(raw.encode('utf-8'))>65535:raise ValueError('Motion capture request exceeds protocol bound')
            deadline=time.monotonic()+float(timeout_seconds)
            self.process.stdin.write(raw+'\n');self.process.stdin.flush();self.stats['requests']+=1
            response=self._response(deadline)
            if time.monotonic()>deadline:raise TimeoutError('Late motion capture response rejected')
            self.stats['replies']+=1
            if response.get('requestId')!=request_id:raise ValueError('Motion capture response ID mismatch')
            if response.get('errorCode')=='artifact_budget_exhausted':raise StorageBudgetExceeded(response.get('error','artifact_budget_exhausted'))
            if response.get('error'):raise RuntimeError(response['error'])
            packet=response.get('packet')
            if (not isinstance(packet,dict) or packet.get('ownerKind')!='motion_trial' or
                packet.get('runId')!=self.run_id or packet.get('workerId')!=self.worker_id or
                packet.get('ownerInstance')!=self.owner_instance or packet.get('captureRequestId')!=request_id or
                packet.get('windowId')!=window.get('windowId') or 'missionId' in packet):
                raise ValueError('Motion capture packet identity mismatch')
            # No parent receive time is inserted into this disk-identical packet.
            return packet
        except Exception:
            self.close();raise
        finally:self.inflight.release()

    def close(self):
        with self.close_lock:
            self.closed=True
            if self.process is None:
                self.stats['exitConfirmed']=True;return copy.deepcopy(self.stats)
            if self.process.stdin:
                try:self.process.stdin.close()
                except (OSError,ValueError):pass
            try:self.process.wait(timeout=.25)
            except subprocess.TimeoutExpired:
                if self.handle is None or self.process_identity is None:
                    # The Popen object itself is a generation-bound OS process handle.
                    self.process.terminate();self.process.wait(timeout=2.)
                elif not self.handle.exited():self.handle.terminate(self.process_identity,timeout_ms=2000)
            try:self.process.wait(timeout=.25)
            except subprocess.TimeoutExpired:pass
            self.stats['exitConfirmed']=self.process.poll() is not None and (self.handle is None or self.handle.exited())
            if self.stats['exitConfirmed']:
                if self.reader:self.reader.join(timeout=.25)
                if self.process.stdout:
                    try:self.process.stdout.close()
                    except (OSError,ValueError):pass
                if self.handle:self.handle.close();self.handle=None
            self.stats['protocolFault']=self.protocol_fault
            self.stats['bytesObserved']=sum(p.stat().st_size for p in (self.folder/'observations').rglob('*') if p.is_file())
            return copy.deepcopy(self.stats)
