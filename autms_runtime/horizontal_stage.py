"""Pure, finite supervisor for one reviewed +X 0.4m route and home return.

Only the sole executor can turn proposals into native commands. Stop receipts
do not establish stationarity. This supervisor has no SDK, disk or network IO.
"""
import copy
import math
import time
import uuid

from .vertical_guard import GuardConflict, _binding, _finite, _point, _telemetry, _text


def _plan(value, origin, now):
    if (not isinstance(value, dict) or
            value.get('scope') != 'native_horizontal_out_and_back_trial_only' or
            value.get('state') != 'simulation_horizontal_trial_reviewed' or
            value.get('frame') != 'vehicle_local_ned' or
            value.get('routeAxis') != 'vehicle_local_ned_positive_x_not_body_forward' or
            value.get('nominalRiseMeters') != 2.8 or value.get('horizontalOffsetMeters') != .4 or
            value.get('deviationBounds') != dict(maxCrossTrackXYMeters=.15, minRiseMeters=2.6, maxRiseMeters=3.) or
            value.get('independentReturnAllowed') is not True or
            value.get('rawOccupancyMasked') is not False or
            value.get('generalFlightEnabled') is not False or
            value.get('executionEligible') is not False or
            value.get('pathCheck', {}).get('geometryState') != 'clear' or
            value.get('completeSweptVolume', {}).get('result', {}).get('status') != 'free_sampled' or
            value.get('completeSweptVolume', {}).get('result', {}).get('coverageComplete') is not True):
        raise ValueError('A fixed independently reviewed horizontal plan is required')
    if _point(value.get('origin')) != origin:raise ValueError('Reviewed original home differs')
    start = dict(origin, z=origin['z']-2.8)
    expected = [start, dict(start, x=start['x']+.4), start]
    route = value.get('airborneRoute')
    if not isinstance(route, list) or len(route) != 3 or any(_point(a) != b for a,b in zip(route, expected)):
        raise ValueError('Only the fixed reviewed out-and-back route is supported')
    result = copy.deepcopy(value)
    result['sourceValidUntilMonotonic'] = _finite(value.get('sourceValidUntilMonotonic'), now, now+60., 'source expiry')
    if result['sourceValidUntilMonotonic'] <= now:raise ValueError('Reviewed source has expired')
    return result


class HorizontalStage:
    def __init__(self, binding, origin, reviewed_plan, anchor_z, heartbeat_deadline, clock=time.monotonic):
        self.binding = _binding(binding);self.origin = _point(origin);self.clock = clock
        self._now = _finite(clock(), 0, 1e15, 'monotonic clock')
        self.plan = _plan(reviewed_plan, self.origin, self._now)
        self.anchor_z = _finite(anchor_z, self.origin['z']-3., self.origin['z']-2.6, 'hold altitude')
        self._deadline = _finite(heartbeat_deadline, self._now, self._now+3., 'inherited heartbeat deadline')
        if self._deadline <= self._now:raise GuardConflict('Expired lease cannot start horizontal motion')
        self._started = self._now;self._phase_at = self._now;self._leg_at = self._now
        self._last_receive = self._now;self._last_stamp = None;self._last_sample = None
        self._last_pulse_at = None;self._pulse_counts = dict(outbound=0, returning=0)
        self._pending = None;self._receipts = {};self._stop_at = None;self._stable_since = None
        self._brake_episode=0;self._brake_attempts=0;self._brake_episode_open=False
        self._brake_requested_at=None
        self._stop_confirmed = False;self._expired = False;self._quarantined = False
        self._reasons = [];self._independent = False;self._first_sample = True
        self.phase = 'outbound';self._handoff = False
        self.checkpoint = dict(state='pending', evidenceState='not_collected')

    def _matches(self, binding):
        try:return _binding(binding) == self.binding
        except ValueError:return False

    def _proposal(self, action, parameters):
        if self._pending is None:
            self._pending = dict(id='horizontal-proposal-'+uuid.uuid4().hex, action=action, parameters=parameters)

    def _stop(self, phase):
        changed=self.phase!=phase
        self.phase = phase;self._phase_at = self._now
        if not self._brake_episode_open:
            self._brake_episode+=1;self._brake_attempts=0;self._brake_episode_open=True
        if changed:self._stable_since=None;self._stop_confirmed=False
        # A fault cannot cancel and immediately replace an in-flight brake.
        if self._pending is not None and self._pending['action']=='brake_hold_z':return
        self._pending=None
        if self._stop_at is not None and self._now-self._stop_at<4.:return
        if self._brake_attempts>=2:
            self._quarantined=True;self._handoff=False
            if 'horizontal_brake_budget_exhausted' not in self._reasons:
                self._reasons.append('horizontal_brake_budget_exhausted')
            return
        self._brake_attempts+=1;self._brake_requested_at=self._now
        self._stop_at=None;self._stable_since=None;self._stop_confirmed=False
        self._proposal('brake_hold_z',dict(hold_z=self.anchor_z))

    def _fault(self, reason, hard=False):
        if reason not in self._reasons:
            self._reasons.append(reason)
            self._stop('fault_stopping' if hard else 'recovery_stopping')
        if hard:self._quarantined = True;self._handoff = False
        elif not self._quarantined:self._independent = True

    def _time(self):
        try:now = _finite(self.clock(), self._now, 1e15, 'monotonic clock')
        except ValueError:
            self._fault('monotonic_clock_invalid_or_reversed', True)
            return self._now
        self._now = now
        if now >= self._deadline and not self._expired:
            self._expired = True;self._fault('heartbeat_expired')
        if not self._handoff and now-self._last_receive > .5:
            self._fault('telemetry_receive_timeout', True)
        if not self._handoff and now >= self.plan['sourceValidUntilMonotonic']:
            self._fault('reviewed_source_expired', True)
        if not self._handoff and now-self._started > 24.:
            self._fault('horizontal_total_budget_exhausted', True)
        if self._brake_episode_open and not self._stop_confirmed:
            if self._stop_at is not None and now-self._stop_at>=4.:
                self._fault('horizontal_brake_not_confirmed',True)
                # At most one fallback after the first finite brake has expired.
                if self._pending is None:self._stop('fault_stopping')
            elif (self._stop_at is None and self._brake_requested_at is not None and
                    now-self._brake_requested_at>=4.):
                self._fault('horizontal_brake_receipt_timeout',True)
        return now

    def heartbeat(self, binding):
        if not self._matches(binding):raise GuardConflict('Wrong execution binding')
        self._time()
        if self._expired or self._quarantined:raise GuardConflict('Expired or quarantined stage cannot be revived')
        self._deadline = self._now+3.
        return self._report()

    def abort(self, binding):
        if not self._matches(binding):raise GuardConflict('Wrong execution binding')
        self._time();self._fault('operator_abort')
        return self._report()

    def fail(self, reason):
        self._time();self._fault(_text(reason, 'failure reason', 200), True)
        return self._report()

    def ack(self, proposal_id, receipts):
        """Record exact transport receipts once; repeated exact ACK is harmless."""
        _text(proposal_id, 'proposal ID')
        if proposal_id in self._receipts:
            if receipts != self._receipts[proposal_id]:raise GuardConflict('Proposal already has different receipts')
            return self._report()
        proposal = self._pending
        if proposal is None or proposal['id'] != proposal_id:raise GuardConflict('No matching current proposal')
        expected = {'brake_hold_z'} if proposal['action'] == 'brake_hold_z' else {'nudge_horizontal'}
        if not isinstance(receipts, dict) or set(receipts) != expected:raise ValueError('Exact native receipt set required')
        for receipt in receipts.values():_text(receipt, 'native receipt')
        self._receipts[proposal_id] = copy.deepcopy(receipts);self._pending = None
        # The receipt time is conservatively the post-return time, never proposal time.
        now = _finite(self.clock(), self._now, 1e15, 'receipt monotonic time');self._now = now
        if proposal['action'] == 'brake_hold_z':
            self._stop_at = now;self._stable_since = None;self._stop_confirmed = False
        else:
            leg = 'returning' if self.phase == 'returning' else 'outbound'
            self._pulse_counts[leg] += 1;self._last_pulse_at = now
            # Only a new actual movement receipt ends the previous brake episode.
            self._brake_episode_open=False;self._stop_at=None;self._brake_requested_at=None
            self._stable_since=None;self._stop_confirmed=False
        return self._report()

    def _positions_legal(self, sample, reference):
        if sample['landed'] or not sample['apiControl']:return False
        if sample['speed'] > .5 or sample['tiltDeg'] > 15.:return False
        for p in (sample['position'], reference):
            x=p['x']-self.origin['x'];y=p['y']-self.origin['y'];rise=self.origin['z']-p['z']
            if not (-.15-1e-9 <= x <= .55+1e-9 and abs(y) <= .15+1e-9 and
                    2.6-1e-9 <= rise <= 3.+1e-9 and abs(p['z']-self.anchor_z) <= .15+1e-9):return False
        a=sample['position'];b=reference
        return math.hypot(a['x']-b['x'],a['y']-b['y']) <= .5 and abs(a['z']-b['z']) <= .3

    def _home(self, sample, reference):
        return all(math.hypot(p['x']-self.origin['x'],p['y']-self.origin['y']) <= .05+1e-9 for p in (sample['position'], reference))

    def _target(self, sample, reference):
        return all(math.hypot(p['x']-self.origin['x']-.4,p['y']-self.origin['y']) <= .05+1e-9 for p in (sample['position'], reference))

    def step(self, telemetry, binding, received_at, collision_event=False):
        now=self._time()
        if not self._matches(binding):
            self._fault('execution_binding_changed', True);return self._report()
        try:
            sample=_telemetry(telemetry);reference=_point(telemetry.get('referencePosition'))
            received=_finite(received_at, max(0.,now-.5), now, 'telemetry receive time')
            skew=_finite(telemetry.get('positionSampleSkewSeconds'), 0., .1, 'reference sample skew')
            stamp=int(sample['sensorTimestampNs'])
            if (self._last_stamp is not None and (stamp <= self._last_stamp or received < self._last_receive)):
                raise ValueError('Frozen, reversed or stale telemetry')
            if type(collision_event) is not bool:raise ValueError('Explicit collision event state required')
        except ValueError:
            self._fault('telemetry_invalid_stale_or_reversed', True);return self._report()
        self._last_receive=received;self._last_stamp=stamp;self._last_sample=sample
        if collision_event:self._fault('new_collision', True)
        if not self._positions_legal(sample, reference):self._fault('horizontal_envelope_or_ownership_fault', True)
        if self._first_sample:
            self._first_sample=False
            if not self._home(sample, reference) or sample['speed'] > .05:
                self._fault('horizontal_entry_not_stationary_home', True)
        if self._quarantined:return self._report()
        if self._handoff:
            if not self._home(sample, reference) or sample['speed'] > .05:
                self._fault('motion_after_home_confirmation', True)
            return self._report()
        if self.phase in ('outbound', 'returning'):
            returning=self.phase=='returning'
            # Both estimates must be within endpoint tolerance before requesting stop.
            if (returning and self._home(sample,reference) or not returning and self._target(sample,reference)):
                self._stop('home_stopping' if returning else 'outbound_stopping')
            elif now-self._leg_at > 8. or self._pulse_counts[self.phase] >= 30:
                self._fault('return_budget_exhausted' if returning else 'outbound_budget_exhausted', returning)
            elif self._pending is None and (self._last_pulse_at is None or now-self._last_pulse_at >= .2-1e-9):
                self._proposal('nudge_horizontal', dict(direction=-1 if returning else 1,hold_z=self.anchor_z))
        elif self.phase in ('outbound_stopping','home_stopping','recovery_stopping'):
            if self._stop_at is not None and received >= self._stop_at and sample['speed'] <= .05:
                self._stable_since=received if self._stable_since is None else self._stable_since
                self._stop_confirmed=received-self._stable_since >= 1.-1e-9
            else:self._stable_since=None;self._stop_confirmed=False
            if self._stop_confirmed:
                if self.phase=='outbound_stopping':
                    if not self._target(sample,reference):self._fault('checkpoint_drift_after_stop', True)
                    else:
                        self.checkpoint.update(state='visited',sensorTimestampNs=sample['sensorTimestampNs'],position=copy.deepcopy(sample['position']))
                        self.phase='checkpoint';self._phase_at=now
                elif self.phase=='home_stopping' or self._home(sample,reference):
                    if not self._home(sample,reference):self._fault('home_drift_after_stop', True)
                    else:self.phase='home_confirmed';self._handoff=True
                else:
                    self.phase='returning';self._leg_at=now;self._last_pulse_at=None
        elif self.phase=='checkpoint':
            if not self._target(sample,reference) or sample['speed'] > .05:
                self._fault('checkpoint_drift_during_dwell', True)
            elif now-self._phase_at >= 1.-1e-9:
                self.phase='returning';self._leg_at=now;self._last_pulse_at=None
        return self._report()

    def _report(self):
        return dict(scope='native_horizontal_out_and_back_trial_only',phase=self.phase,
            binding=copy.deepcopy(self.binding),pendingProposal=copy.deepcopy(self._pending),
            handoffReady=self._handoff,completed=self._handoff,quarantined=self._quarantined,
            reason=self._reasons[0] if self._reasons else None,firstReason=self._reasons[0] if self._reasons else None,
            reasons=list(self._reasons),independentRecovery=self._independent,
            heartbeatExpired=self._expired,heartbeatDeadline=self._deadline,
            sourceValidUntilMonotonic=self.plan['sourceValidUntilMonotonic'],
            checkpoint=copy.deepcopy(self.checkpoint),pulseCounts=copy.deepcopy(self._pulse_counts),
            checkpointRemainingSeconds=max(0.,1.-(self._now-self._phase_at)) if self.phase=='checkpoint' else 0.,
            stopConfirmed=self._stop_confirmed,stopReceiptRecorded=self._stop_at is not None,
            brakeEpisode=self._brake_episode,brakeAttempts=self._brake_attempts,
            maxBrakeAttemptsPerEpisode=2,brakeDurationSeconds=4.,
            brakeDeadlineMonotonic=None if self._stop_at is None else self._stop_at+4.,
            missionSuccess='unknown',acceptedAsCompletionEvidence=False,retainOwnership=True,
            landingProposed=False,motionReplayAllowed=False)

    def status(self):
        self._time();return self._report()
