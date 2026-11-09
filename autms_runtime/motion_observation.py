"""Runtime-side observer. No SDK, flight commands, image RPC or control-tick waits."""
import copy
import hashlib
import json
import math
from pathlib import Path
import threading
import time
import uuid

from .motion_capture_ledger import MotionCaptureLedger,normalize_budget
from .motion_capture_session import MotionCaptureSession
from .vertical_guard import _binding
from .store import Conflict


def frozen_context(state):
    bound=_binding(state['grant']['binding']);profile=state['horizontalAuthorization']['profile']
    reference=state['horizontalAuthorization']['reference']
    if state.get('captureMode')!='checkpoint_rgbd_once':raise ValueError('This run has no observation contract')
    scene=json.dumps(bound['sceneGeneration'],sort_keys=True).encode('utf-8')
    return dict(runId=bound['runId'],commandVersion=0,taskIndex=0,taskVersion=1,planVersion=1,
        sceneVersion='scene-'+hashlib.sha256(scene).hexdigest()[:24],
        mapVersion='B-grid-'+profile['sourceWorldGrid']['sha256'][:24],
        sensorVersion='rgbd640-'+profile['settingsSha256'][:24],homeVersion=profile['sourceBaseAdmission']['id'],
        runConfigId=reference['id'],runConfigDigest=reference['artifactSha256'],
        sensor=dict(cameraName='0',vehicleName='',width=640,height=360,horizontalFovDegrees=90.))


def local_window(window,binding,started,received):
    """One clock domain here; executor supplies a duration, never its absolute clock."""
    if not isinstance(window,dict) or window.get('state')!='open' or _binding(window.get('binding'))!=binding:
        raise ValueError('No current matching observation window')
    remaining=window.get('remainingSeconds')
    if (type(remaining) not in (int,float) or not math.isfinite(remaining) or not 0<remaining<=1 or
        not 0<=received-started<=.5):raise ValueError('Observation window or status response expired')
    # Subtract the complete round trip rather than assuming synchronized host clocks.
    deadline=received+remaining-(received-started)
    if deadline<=received:raise ValueError('No observation time remains')
    return dict(copy.deepcopy(window),runtimeDeadlineMonotonic=deadline)


class MotionObservationManager:
    def __init__(self,runtime,ledger=None,session_factory=MotionCaptureSession,clock=time.monotonic):
        self.runtime=runtime;self.clock=clock;self.session_factory=session_factory
        self.ledger=ledger or MotionCaptureLedger(runtime.store.root,runtime.session)
        self.threads={};self.sessions={};self.lock=threading.RLock();self.recovery_error=None

    def recover_pending(self):
        try:
            for record in self.ledger.pending():
                if record.get('runId'):self.ledger.reconcile(record['runId'])
        except Exception as error:self.recovery_error=type(error).__name__+': '+str(error)[:240]

    def begin(self,state,budget):
        from .dispatch import CaptureNotStarted
        binding=_binding(state['grant']['binding']);run_id=binding['runId']
        with self.lock:
            try:
                context=frozen_context(state);budget=normalize_budget(budget)
                if run_id in self.threads:raise Conflict('Observation runner already exists; no replay')
                record=self.ledger.reserve(run_id,binding,budget)
                thread=threading.Thread(target=self._run,args=(run_id,binding,context,budget),daemon=True)
                self.threads[run_id]=thread;thread.start()
                return record
            except Exception as error:
                if self.confirm_not_started(run_id):
                    raise CaptureNotStarted(run_id,'Capture preparation failed before a ledger, thread or worker existed: '+type(error).__name__) from None
                raise

    def confirm_not_started(self,run_id):
        """Read-only corroboration; never treats an empty/partial ledger as no worker."""
        import re
        if not isinstance(run_id,str) or not re.fullmatch(r'vertical-[a-f0-9]{32}',run_id):return False
        with self.lock:
            if run_id in self.threads or run_id in self.sessions:return False
            root=self.runtime.store.root
            if (root/'motion_capture_unresolved.json').exists():return False
            for path in (root/'motion_captures',root/'motion_captures'/run_id):
                if path.is_symlink():return False
                try:
                    if getattr(path.lstat(),'st_file_attributes',0)&0x400:return False
                except FileNotFoundError:pass
            return not (root/'motion_captures'/run_id).exists()

    def _run(self,run_id,binding,context,budget):
        session=None;request_id=None;received_at=None;packet=None;reason=None
        try:
            worker_id='motion-worker-'+uuid.uuid4().hex
            session=self.session_factory(self.runtime.workspace,self.runtime.store.root,run_id,self.runtime.session,worker_id,
                on_spawn=lambda identity:self.ledger.register_worker(run_id,worker_id,identity))
            with self.lock:self.sessions[run_id]=session
            session.prepare()  # The flight heartbeat runs in a different thread.
            wait_deadline=self.clock()+70.
            while not self.runtime.closed.is_set() and self.clock()<wait_deadline:
                started=self.clock();state=self.runtime.executor_request('vertical-trial',timeout=.6);received=self.clock()
                if state.get('runId')!=run_id or _binding(state.get('grant',{}).get('binding'))!=binding:
                    raise ValueError('Observation runner lost its exact run binding')
                if not state.get('active') or state.get('quarantined'):
                    reason='motion_finished_or_quarantined_before_capture';break
                if state.get('reason'):
                    reason='motion_interrupted_before_capture';break
                window=state.get('captureWindow')
                if window and window.get('state')=='open':
                    try:window=local_window(window,binding,started,received)
                    except ValueError:
                        reason='observation_window_expired';break
                    window['runtimeDeadlineMonotonic']=min(window['runtimeDeadlineMonotonic'],
                        self.clock()+budget['maxRequestSeconds'])
                    if window['runtimeDeadlineMonotonic']-self.clock()<.05:
                        reason='insufficient_observation_window';break
                    request_id='motion-capture-'+uuid.uuid4().hex
                    self.ledger.request(run_id,request_id,window)  # Commit ID/cost before sending.
                    remaining=min(budget['maxRequestSeconds'],window['runtimeDeadlineMonotonic']-self.clock())
                    if remaining<=0:raise TimeoutError('Window expired after request reservation; no send')
                    packet=session.capture(context,window,budget['maxArtifactBytes'],remaining,request_id)
                    received_at=self.clock()
                    if received_at>window['runtimeDeadlineMonotonic']:
                        raise TimeoutError('Late observation response is not evidence')
                    authority=self.runtime.executor_request('vertical-trial',timeout=.4)
                    confirmed=authority.get('captureWindow') or {}
                    if (self.runtime.closed.is_set() or authority.get('reason') or authority.get('quarantined') or
                        authority.get('runId')!=run_id or _binding(authority.get('grant',{}).get('binding'))!=binding or
                        confirmed.get('state')!='open' or confirmed.get('windowId')!=window['windowId'] or
                        self.clock()>window['runtimeDeadlineMonotonic']):
                        raise ValueError('Observation window or control authority changed before adoption')
                    break
                if (state.get('captureWindow') or {}).get('state')=='closed':
                    reason='observation_window_closed_without_capture';break
                self.runtime.closed.wait(.075)
            else:reason='runtime_closed_or_observation_wait_timeout'
        except Exception as error:
            reason=type(error).__name__+': '+str(error)[:240]
        finally:
            stats=dict(processStarts=0,exitConfirmed=True)
            try:
                if session is not None:stats=session.close()
                if stats.get('protocolFault'):reason=reason or 'capture_protocol_fault:'+str(stats['protocolFault'])[:200]
            except Exception as error:
                reason=reason or 'capture_close_failed:'+type(error).__name__
                stats=dict(processStarts=1,exitConfirmed=False,reason=reason)
                self.recovery_error=type(error).__name__+': '+str(error)[:240]
            try:
                if request_id:
                    self.ledger.finish_request(run_id,request_id,packet=packet,error=reason,
                        result_received_at=received_at if received_at is not None else self.clock())
            except Exception as error:self.recovery_error=type(error).__name__+': '+str(error)[:240]
            try:
                if reason:stats=dict(stats,reason=reason)
                self.ledger.finish_worker(run_id,stats)
            except Exception as error:
                # The marker remains. Restart/reconcile never promotes an orphan image.
                self.recovery_error=type(error).__name__+': '+str(error)[:240]
            finally:
                with self.lock:self.sessions.pop(run_id,None)

    def reconcile(self,run_id):
        with self.lock:
            thread=self.threads.get(run_id)
            if thread and thread.is_alive():raise Conflict('Observation worker thread is still active')
            return self.ledger.reconcile(run_id)

    def read(self,run_id):
        try:return self.ledger.read(run_id)
        except FileNotFoundError:return None

    def pending(self):return self.ledger.pending()

    def active(self):
        with self.lock:return any(thread.is_alive() for thread in self.threads.values())

    def close(self):
        with self.lock:threads=list(self.threads.values())
        for thread in threads:thread.join(timeout=10)
