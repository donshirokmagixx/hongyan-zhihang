"""Capacity-one read-only snapshot handoff to the sole executor worker.

HTTP threads wait on an Event. Only ``poll`` touches the adapter, and it releases
the handoff lock before doing so. Cancelled/late snapshots never revive a waiter.
No action, control token or flight permission is produced by this helper.
"""
import copy
import json
import math
import re
import threading
import time


class PreflightConflict(RuntimeError):
    pass


class PreflightUnavailable(RuntimeError):
    pass


class PreflightTimeout(TimeoutError):
    pass


class _Ticket:
    def __init__(self, deadline):
        self.deadline=deadline
        self.event=threading.Event()
        self.done=False
        self.result=None
        self.error=None


def _snapshot(value):
    if not isinstance(value,dict) or set(value)!=set(('telemetry','settingsSha256')):
        raise ValueError('Snapshot must contain telemetry and settingsSha256 only')
    if not isinstance(value['settingsSha256'],str) or not re.fullmatch(r'[a-f0-9]{64}',value['settingsSha256']):
        raise ValueError('Snapshot settings digest is missing or invalid')
    telemetry=value['telemetry']
    required=('position','orientation','landed','apiControl','speed','sensorTimestampNs')
    if not isinstance(telemetry,dict) or any(field not in telemetry for field in required):
        raise ValueError('Snapshot telemetry is incomplete')
    stamp=telemetry['sensorTimestampNs']
    if not isinstance(stamp,str) or not re.fullmatch(r'[1-9][0-9]{0,29}',stamp):
        raise ValueError('Snapshot needs a positive sensor timestamp string')
    if type(telemetry['landed']) is not bool or type(telemetry['apiControl']) is not bool:
        raise ValueError('Snapshot telemetry needs actual boolean state')
    speed=telemetry['speed']
    if type(speed) not in (int,float) or not math.isfinite(speed) or not 0<=speed<=1000000:
        raise ValueError('Invalid snapshot speed')
    for field,axes in (('position',('x','y','z')),('orientation',('w','x','y','z'))):
        vector=telemetry[field]
        if (not isinstance(vector,dict) or set(vector)!=set(axes) or any(
            type(vector[axis]) not in (int,float) or not math.isfinite(vector[axis]) or
            abs(vector[axis])>1000000 for axis in axes)):
            raise ValueError('Invalid snapshot '+field)
    norm=sum(v*v for v in telemetry['orientation'].values())
    if abs(norm-1.)>1e-3:
        raise ValueError('Snapshot orientation must be a unit quaternion')
    encoded=json.dumps(value,allow_nan=False,ensure_ascii=False)
    if len(encoded.encode('utf-8'))>64*1024:
        raise ValueError('Snapshot exceeds read-only handoff limit')
    return copy.deepcopy(value)


class IdlePreflightContext:
    def __init__(self,clock=time.monotonic):
        if not callable(clock):raise ValueError('Expected a monotonic clock')
        self._clock=clock
        self._lock=threading.Lock()
        self._pending=None
        self._inflight=None
        self._closed=False

    @property
    def pending(self):
        # An expired HTTP waiter does not imply that its adapter RPC has exited.
        with self._lock:return self._pending is not None or self._inflight is not None

    def _now(self):
        value=self._clock()
        if type(value) not in (int,float) or not math.isfinite(value) or value<0:
            raise ValueError('Invalid monotonic clock reading')
        return float(value)

    @staticmethod
    def _finish(ticket,result=None,error=None):
        ticket.done=True
        ticket.result=result
        ticket.error=error
        ticket.event.set()

    def request(self,timeoutSeconds=4.):
        if type(timeoutSeconds) not in (int,float) or not math.isfinite(timeoutSeconds) or not 0<timeoutSeconds<=5:
            raise ValueError('Snapshot timeout must be greater than zero and at most five seconds')
        with self._lock:
            if self._closed:raise PreflightUnavailable('Preflight context is closing')
            if self._pending is not None or self._inflight is not None:
                raise PreflightConflict('A preflight snapshot is already pending')
            ticket=_Ticket(self._now()+float(timeoutSeconds))
            self._pending=ticket
        ticket.event.wait(timeoutSeconds)
        with self._lock:
            if not ticket.done:
                if self._pending is ticket:self._pending=None
                self._finish(ticket,error=PreflightTimeout('Preflight snapshot timed out'))
            if ticket.error is not None:raise ticket.error
            return copy.deepcopy(ticket.result)

    def poll(self,adapter,idle,executorInstance):
        """Called by the sole adapter worker. Never wait for an HTTP thread."""
        with self._lock:
            if self._closed or self._inflight is not None or self._pending is None:return False
            ticket=self._pending
            if self._now()>=ticket.deadline:
                self._pending=None
                self._finish(ticket,error=PreflightTimeout('Preflight snapshot expired before refresh'))
                return True
            if (idle is not True or not isinstance(executorInstance,str) or
                not executorInstance or executorInstance!=executorInstance.strip() or len(executorInstance)>200):
                self._pending=None
                self._finish(ticket,error=PreflightUnavailable('Executor is not available for an idle snapshot'))
                return True
            self._inflight=ticket
        result=None;error=None
        try:
            snapshot=_snapshot(adapter.vertical_snapshot())
            refreshed=self._now()
            result=dict(snapshot=snapshot,refreshedMonotonic=refreshed,executorInstance=executorInstance)
        except Exception as failure:
            error=PreflightUnavailable('Read-only preflight refresh failed: '+type(failure).__name__)
        with self._lock:
            if self._inflight is ticket:self._inflight=None
            if self._pending is not ticket or ticket.done:return True
            self._pending=None
            if self._closed:
                self._finish(ticket,error=PreflightUnavailable('Preflight context is closing'))
            elif self._now()>=ticket.deadline:
                self._finish(ticket,error=PreflightTimeout('Preflight snapshot arrived after its deadline'))
            else:
                self._finish(ticket,result=result,error=error)
        return True

    def shutdown(self):
        with self._lock:
            self._closed=True
            ticket=self._pending;self._pending=None
            if ticket is not None and not ticket.done:
                self._finish(ticket,error=PreflightUnavailable('Preflight context is closing'))
