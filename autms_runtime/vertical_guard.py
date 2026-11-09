"""Pure vertical-motion monitoring contract; no RPC, replay or flight permit.

The sole executor supplies trusted monotonic receive times and telemetry.  A
stop transport receipt is distinct from observed motion stopping.  This module
only proposes stop/hold and keeps ownership while airborne or unconfirmed.
"""
import copy
import math
import re
import time
import uuid


class GuardConflict(ValueError):
    pass


def _finite(value,low,high,name):
    if type(value) not in (int,float):raise ValueError('Invalid '+name)
    try:valid=math.isfinite(value) and low<=value<=high
    except OverflowError:valid=False
    if not valid:raise ValueError('Invalid '+name)
    return float(value)


def _text(value,name,maximum=128):
    if (not isinstance(value,str) or not 1<=len(value)<=maximum or value.strip()!=value or
        any(ord(c)<32 for c in value)):
        raise ValueError('Invalid '+name)
    return value


def _binding(value):
    keys={'executorInstance','runId','commandId','planSha256','sceneGeneration'}
    if not isinstance(value,dict) or set(value)!=keys:raise ValueError('Explicit execution binding required')
    result={name:_text(value[name],name) for name in ('executorInstance','runId','commandId')}
    sha=value['planSha256']
    if not isinstance(sha,str) or not re.fullmatch(r'[a-f0-9]{64}',sha):raise ValueError('Invalid planSha256')
    scene=value['sceneGeneration']
    if (not isinstance(scene,dict) or set(scene)!={'pid','creationTicks','executable'} or
        type(scene['pid']) is not int or scene['pid']<=0 or
        not isinstance(scene['creationTicks'],str) or not re.fullmatch(r'[0-9]{1,24}',scene['creationTicks']) or
        int(scene['creationTicks'])<=0):raise ValueError('Invalid scene generation')
    result['planSha256']=sha
    result['sceneGeneration']=dict(pid=scene['pid'],creationTicks=scene['creationTicks'],
        executable=_text(scene['executable'],'scene executable',4096).replace('\\','/').casefold())
    return result


def _point(value):
    if not isinstance(value,dict) or set(value)!={'x','y','z'}:raise ValueError('Explicit NED xyz required')
    return {axis:_finite(value[axis],-1000000,1000000,'position '+axis) for axis in ('x','y','z')}


def _limits(value):
    ranges=dict(riseMeters=(0,3),maxHorizontalDriftMeters=(.001,2.5),
        maxSpeedMetersPerSecond=(.001,3),maxTiltDegrees=(.001,30),
        heartbeatTtlSeconds=(.1,3),maxTelemetryAgeSeconds=(.05,3),
        settleSeconds=(.1,10),stationarySpeedMetersPerSecond=(0,.1),
        maxDescentMeters=(0,.2),targetToleranceMeters=(0,.2))
    if (not isinstance(value,dict) or set(value)!=set(ranges)|{'reviewState','landingAllowed'} or
        value['reviewState']!='reviewed' or type(value['landingAllowed']) is not bool):
        raise ValueError('Explicit reviewed vertical limits required')
    result={key:_finite(value[key],lo,hi,key) for key,(lo,hi) in ranges.items()}
    if result['stationarySpeedMetersPerSecond']>result['maxSpeedMetersPerSecond']:
        raise ValueError('Stationary bound exceeds maximum speed')
    if result['targetToleranceMeters']>result['riseMeters']:
        raise ValueError('Target tolerance exceeds requested rise')
    result.update(reviewState='reviewed',landingAllowed=value['landingAllowed'])
    return result


def _telemetry(value):
    if not isinstance(value,dict):raise ValueError('Telemetry required')
    stamp=value.get('sensorTimestampNs')
    if (not isinstance(stamp,str) or not re.fullmatch(r'[0-9]{1,20}',stamp) or
        not 0<int(stamp)<2**64):raise ValueError('Invalid telemetry timestamp')
    if type(value.get('landed')) is not bool or type(value.get('apiControl')) is not bool:
        raise ValueError('Explicit ground/API state required')
    return dict(sensorTimestampNs=stamp,position=_point(value.get('position')),
        speed=_finite(value.get('speed'),0,1000,'speed'),
        tiltDeg=_finite(value.get('tiltDeg'),0,180,'tilt'),landed=value['landed'],apiControl=value['apiControl'])


class VerticalGuard:
    """In-memory advisory monitor; reconstructed unresolved work is quarantined.

    ``observe(..., received_at)`` requires the trusted executor's monotonic
    receive time of this exact cached sample, not the time an HTTP client reads
    it. ``note_stop_sent`` only records transport; fresh stationary observations
    sustained through ``settleSeconds`` separately establish stop confirmation.
    """
    def __init__(self,binding,origin,limits,clock=time.monotonic,restored=False,initial_heartbeat_deadline=None):
        if type(restored) is not bool:raise ValueError('Explicit restored flag required')
        self.binding=_binding(binding);self.origin=_point(origin);self.limits=_limits(limits)
        self.clock=clock
        self._now=_finite(clock(),0,1e15,'monotonic clock')
        maximum=self._now+self.limits['heartbeatTtlSeconds']
        self._deadline=(maximum if initial_heartbeat_deadline is None else
            _finite(initial_heartbeat_deadline,0,maximum,'inherited heartbeat deadline'))
        self._last_receive=self._now;self._last_stamp=None;self._last_sample=None
        self._last_sample_receive=None;self._stable_since=None;self._stop_sent_at=None
        self._stop_receipt=None;self._stop_request=None;self._stop_confirmed=False
        self._expired=self._deadline<=self._now;self._quarantined=False;self._reasons=[]
        if self._expired:self._request_stop('heartbeat_expired')
        if restored:self._request_stop('unresolved_restart',quarantine=True)

    def _request_stop(self,reason,quarantine=False):
        changed=reason not in self._reasons
        if changed:self._reasons.append(reason)
        invalidate=changed or (quarantine and self._stop_confirmed)
        if invalidate and self._stop_receipt is not None:
            self._stop_request=None;self._stop_receipt=None;self._stop_sent_at=None
        if self._stop_request is None:self._stop_request='vertical-stop-'+uuid.uuid4().hex
        if invalidate:
            self._stable_since=None;self._stop_confirmed=False
        if quarantine:self._quarantined=True

    def _time(self):
        try:current=_finite(self.clock(),0,1e15,'monotonic clock')
        except ValueError:
            self._request_stop('monotonic_clock_invalid',quarantine=True)
            self._last_sample=None;self._stable_since=None;self._stop_confirmed=False
            return self._now
        if current<self._now:
            self._request_stop('monotonic_clock_reversed',quarantine=True)
            self._last_sample=None;self._stable_since=None;self._stop_confirmed=False
            return self._now
        self._now=current
        if not self._expired and current>=self._deadline:
            self._expired=True;self._request_stop('heartbeat_expired')
        if current-self._last_receive>self.limits['maxTelemetryAgeSeconds']:
            self._request_stop('telemetry_receive_timeout',quarantine=True)
            self._last_sample=None;self._stable_since=None;self._stop_confirmed=False
        return current

    def _matches(self,binding):
        try:return _binding(binding)==self.binding
        except ValueError:return False

    def heartbeat(self,binding):
        if not self._matches(binding):raise GuardConflict('Wrong execution binding')
        now=self._time()
        if self._expired or self._quarantined:raise GuardConflict('Expired or quarantined guard cannot be revived')
        self._deadline=now+self.limits['heartbeatTtlSeconds']
        return self._report()

    def export_lease_deadline(self,require_live=True):
        """Hand off the existing lease; construction never starts a fresh TTL."""
        if type(require_live) is not bool:raise ValueError('Explicit live requirement needed')
        self._time()
        if require_live and (self._expired or self._quarantined):
            raise GuardConflict('Expired or quarantined lease cannot authorize motion')
        return self._deadline

    def abort(self,binding):
        if not self._matches(binding):raise GuardConflict('Wrong execution binding')
        self._time();self._request_stop('operator_abort')
        return self._report()

    def note_stop_sent(self,binding,receipt_id,request_id):
        if not self._matches(binding):raise GuardConflict('Wrong execution binding')
        self._time()
        if self._stop_request is None or request_id!=self._stop_request:
            raise GuardConflict('No matching current stop request')
        receipt_id=_text(receipt_id,'stop receipt')
        if self._stop_receipt is not None and self._stop_receipt!=receipt_id:
            raise GuardConflict('Stop receipt already recorded; no duplicate command implied')
        if self._stop_receipt is None:
            self._stop_receipt=receipt_id;self._stop_sent_at=self._now
            self._stable_since=None;self._stop_confirmed=False
        return self._report()

    def observe(self,telemetry,binding,received_at):
        now=self._time()
        if not self._matches(binding):
            self._request_stop('execution_binding_changed',quarantine=True)
            self._last_sample=None;self._stable_since=None;self._stop_confirmed=False
            return self._report()
        try:
            received=_finite(received_at,0,1e15,'telemetry receive time')
            sample=_telemetry(telemetry)
            if (received>now or now-received>self.limits['maxTelemetryAgeSeconds'] or
                (self._last_stamp is not None and received<self._last_receive)):
                raise ValueError('Stale or future cached telemetry')
            stamp=int(sample['sensorTimestampNs'])
            if self._last_stamp is not None and stamp<=self._last_stamp:
                raise ValueError('Frozen or reversed telemetry timestamp')
        except ValueError:
            self._request_stop('telemetry_invalid_stale_or_reversed',quarantine=True)
            self._stable_since=None;self._stop_confirmed=False;self._last_sample=None
            return self._report()
        self._last_stamp=stamp;self._last_receive=received
        self._last_sample=sample;self._last_sample_receive=received
        if self._stop_confirmed and sample['speed']>self.limits['stationarySpeedMetersPerSecond']:
            self._request_stop('motion_resumed_after_stop_confirmation')
        p=sample['position'];height=self.origin['z']-p['z']
        drift=math.hypot(p['x']-self.origin['x'],p['y']-self.origin['y'])
        if height>self.limits['riseMeters']+1e-9:self._request_stop('vertical_rise_limit_exceeded')
        if height<-self.limits['maxDescentMeters']-1e-9:self._request_stop('descent_below_origin_limit')
        if drift>self.limits['maxHorizontalDriftMeters']:self._request_stop('horizontal_drift_limit_exceeded')
        if sample['speed']>self.limits['maxSpeedMetersPerSecond']:self._request_stop('speed_limit_exceeded')
        if sample['tiltDeg']>self.limits['maxTiltDegrees']:self._request_stop('tilt_limit_exceeded')
        if (self._stop_request is None and not sample['landed'] and
            height>=self.limits['riseMeters']-self.limits['targetToleranceMeters']):
            self._request_stop('vertical_target_reached')
        fresh_after_stop=(self._stop_sent_at is not None and received>=self._stop_sent_at)
        if self._stop_request and fresh_after_stop and sample['speed']<=self.limits['stationarySpeedMetersPerSecond']:
            self._stable_since=received if self._stable_since is None else self._stable_since
            self._stop_confirmed=received-self._stable_since>=self.limits['settleSeconds']
        else:
            self._stable_since=None;self._stop_confirmed=False
        return self._report()

    def _report(self):
        sample=self._last_sample
        fresh=(sample is not None and self._last_sample_receive is not None and
            0<=self._now-self._last_sample_receive<=self.limits['maxTelemetryAgeSeconds'])
        release=bool(self._stop_confirmed and fresh and sample['landed'] and not sample['apiControl'] and
            sample['speed']<=self.limits['stationarySpeedMetersPerSecond'])
        if release:decision='ground_confirmed_release_eligible';actions=[]
        elif self._stop_confirmed:decision='hold_confirmed_keep_ownership';actions=['hold']
        elif self._stop_request and self._stop_receipt is not None:
            decision='await_stop_confirmation';actions=[]
        elif self._stop_request:decision='request_stop_and_hold';actions=['stop','hold']
        else:decision='monitor';actions=[]
        state='quarantined' if self._quarantined else 'holding' if self._stop_confirmed else 'stop_requested' if self._stop_request else 'monitoring'
        return dict(schemaVersion='1.0',scope='vertical_guard_advisory_only',binding=copy.deepcopy(self.binding),
            state=state,decision=decision,suggestedActions=actions,reasons=list(self._reasons),
            stopRequestId=self._stop_request,stopSent=self._stop_receipt is not None,
            stopReceiptId=self._stop_receipt,stopConfirmed=self._stop_confirmed,
            releaseEligible=release,retainOwnership=not release,heartbeatExpired=self._expired,
            landingAllowed=self.limits['landingAllowed'],landingProposed=False,
            motionReplayAllowed=False,missionSuccess='unknown',executionEligible=False,controlApplied=False)

    def status(self):
        self._time()
        return self._report()
