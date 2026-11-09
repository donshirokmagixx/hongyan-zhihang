"""One persistent read-only subprocess per mission; one outstanding RPC request only."""
import json
from pathlib import Path
import queue
import subprocess
import threading
import time
import uuid

from .budgets import StorageBudgetExceeded
from .configuration import capture_context
from .process_identity import identity


class CaptureSession:
    def __init__(self, workspace, root, mission_id, run_id, clock_session, command=None, timeout=25,
                 worker_id=None,on_spawn=None,on_ready=None,handshake=None):
        self.workspace, self.root = Path(workspace), Path(root)
        self.mission_id, self.run_id, self.clock_session = mission_id, run_id, clock_session
        self.command, self.timeout = command, timeout
        self.worker_id=worker_id or ('worker-'+uuid.uuid4().hex)
        self.on_spawn,self.on_ready=on_spawn,on_ready
        self.handshake=(command is None) if handshake is None else handshake
        self.process = None
        self.reader = None
        self.responses = queue.Queue(maxsize=1)
        self.inflight = threading.Lock()
        self.protocol_fault = None
        self.closed = False
        self.stats = dict(processStarts=0,requests=0,replies=0,queueCapacity=1,queueOverflows=0,
                          exitConfirmed=False,workerPid=None)

    def _start(self):
        args = self.command or [r'E:\anaconda\envs\airsim_drl\python.exe',
            str(self.workspace/'autms_runtime/capture_worker.py'), '--serve',
            '--output', str(self.root/'missions'/self.mission_id/'observations'),
            '--mission-id',self.mission_id,'--run-id',self.run_id,'--session-id',self.clock_session,
            '--worker-id',self.worker_id,'--data-root',str(self.root)]
        log = self.root/'missions'/self.mission_id/'capture-worker.stderr.log'
        log.parent.mkdir(parents=True,exist_ok=True)
        with log.open('a',encoding='utf-8') as errors:
            self.process = subprocess.Popen(args,cwd=str(self.workspace),stdin=subprocess.PIPE,stdout=subprocess.PIPE,
                stderr=errors,text=True,encoding='utf-8',bufsize=1,
                creationflags=getattr(subprocess,'CREATE_NO_WINDOW',0))
        self.stats.update(processStarts=1,workerPid=self.process.pid)
        def read_responses():
            try:
                for line in iter(lambda:self.process.stdout.readline(2_000_000),''):
                    if not line.endswith('\n'):
                        raise ValueError('Capture response exceeds bounded protocol size')
                    message = json.loads(line)
                    try:
                        self.responses.put_nowait(message)
                    except queue.Full:
                        self.stats['queueOverflows'] += 1
                        raise ValueError('Unexpected extra capture response; bounded queue full')
            except Exception as exc:
                self.protocol_fault = type(exc).__name__ + ': ' + str(exc)
        self.reader = threading.Thread(target=read_responses,daemon=True)
        self.reader.start()
        if self.on_spawn:
            self.on_spawn(identity(self.process.pid))
        if self.handshake:
            # No activation can be sent until process registration has committed.
            self.process.stdin.write(json.dumps(dict(kind='activate',workerId=self.worker_id))+'\n')
            self.process.stdin.flush()
            ready=self._response(time.monotonic()+self.timeout)
            expected=dict(kind='ready',workerId=self.worker_id,pid=self.process.pid,
                          missionId=self.mission_id,runId=self.run_id)
            if any(ready.get(k)!=v for k,v in expected.items()):
                raise ValueError('Capture worker readiness identity mismatch')
            if self.on_ready:
                self.on_ready()

    def _response(self,deadline):
        while True:
            if self.protocol_fault:
                raise RuntimeError(self.protocol_fault)
            try:
                return self.responses.get(timeout=min(.1,max(.001,deadline-time.monotonic())))
            except queue.Empty:
                if self.process.poll() is not None:
                    raise RuntimeError('Capture worker exited before replying')
                if time.monotonic()>=deadline:
                    raise TimeoutError('Read-only capture worker timed out')

    def capture(self, record):
        if self.closed:
            raise RuntimeError('Capture session is closed; no automatic restart')
        if record['id'] != self.mission_id or record['runId'] != self.run_id:
            raise ValueError('Capture worker cannot switch mission/run')
        if not self.inflight.acquire(blocking=False):
            raise ValueError('Capture request already in flight; no request backlog')
        try:
            if self.process is None:
                self._start()
            if self.protocol_fault or self.process.poll() is not None:
                raise RuntimeError(self.protocol_fault or 'Capture worker already exited; no automatic restart')
            request_id = record.get('captureRequestId') or ('capture-'+uuid.uuid4().hex)
            remaining = record['contract']['budget']['maxArtifactBytes'] - record['usage']['artifactBytes']
            request = dict(requestId=request_id,context=capture_context(record),maxArtifactBytes=remaining)
            self.process.stdin.write(json.dumps(request,allow_nan=False)+'\n')
            self.process.stdin.flush()
            self.stats['requests'] += 1
            deadline = min(time.monotonic()+self.timeout,
                           record.get('captureDeadlineMonotonicNs',float('inf'))/1e9)
            response=self._response(deadline)
            self.stats['replies'] += 1
            if response.get('requestId') != request_id:
                raise ValueError('Capture response request identity mismatch')
            if response.get('errorCode') == 'artifact_budget_exhausted':
                raise StorageBudgetExceeded(response.get('error','artifact_budget_exhausted'))
            if response.get('error'):
                raise RuntimeError(response['error'])
            packet = response['packet']
            if self.handshake and packet.get('captureRequestId')!=request_id:
                raise ValueError('Capture packet request identity mismatch')
            packet['workerReceivedMonotonicNs'] = time.monotonic_ns()
            return packet
        finally:
            self.inflight.release()

    def close(self):
        self.closed = True
        if self.process is None:
            self.stats['exitConfirmed'] = True
            return dict(self.stats)
        if self.process.stdin:
            try:
                self.process.stdin.close()
            except OSError:
                pass
        try:
            self.process.wait(timeout=1)
        except subprocess.TimeoutExpired:
            self.process.terminate()
            try:
                self.process.wait(timeout=2)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=2)
        self.stats['exitConfirmed'] = self.process.poll() is not None
        if self.reader:
            self.reader.join(timeout=.5)
        if self.process.stdout:
            self.process.stdout.close()
        return dict(self.stats)
